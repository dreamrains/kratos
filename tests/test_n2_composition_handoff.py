"""Local contracts of the approved composition replacement; no natural sign-off."""
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import hashlib
import io
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_n2_publication_simplification import MATRIX, ReceiptAuthor, comparison_registration, sealed_file, run_original, ACTION
from tests.test_n2_request_delivery import RemainingReview
from tests.support.publication_runtime import published_refs


@pytest.mark.parametrize('excluded_issue', [False, True])
def test_excluded_optional_draft_has_no_vote_over_identical_retained_answer(excluded_issue):
    from tests.test_single_review_v8 import request
    from tests.support.audit_return import review_parts, bind
    from data_agent.agent.publication.live_review import scoped_request
    q=request('比较之前应核对分组和观察口径。',curve=False,root=True)
    q['answer_context']={'nodes':[]}
    if excluded_issue:q['parts'][1]['submission_issues']=[{'code':'foreign_ref','reason':'已剔除可选草稿。'}]
    q=scoped_request(q)
    raw={'command':'submit_review','decisions':{'part_0':{'disposition':'accept'},
        'part_1':{'disposition':'accept','reason':'所需字段和限制均在本次实际正文中完整保留。'}}}
    decisions,status=review_parts(q,lambda actual:bind(actual,raw))
    assert status=='reviewed' and decisions['root']['disposition']=='accept'
    raw['decisions']['part_0']={'disposition':'gap'}
    missing,status=review_parts(q,lambda actual:bind(actual,raw))
    assert missing['root']['disposition']!='accept'  # Truly missing retained content still invalidates the vote.


@pytest.mark.parametrize('scenario', ['M01', 'M02', 'M03'])
def test_one_complete_slot_delivers_original_objects_and_useful_analysis(http_engine, tmp_path, monkeypatch, scenario):
    import tests.test_n2_publication_simplification as original
    from plotly.graph_objects import Figure
    monkeypatch.setattr(Figure, 'to_image', lambda *a, **k: (_ for _ in ()).throw(OSError('HTML required')))
    analyses = {
        'M01': '净贡献随销售增加，但成本每单也上升；收入增长不能单独证明投放有效。',
        'M02': '观测留存持续下降，后段绝对降幅收窄。各拟合族在观测区间外的情景分歧明显，不能据样本内拟合优度认定外推可靠。',
        'M03': '各来源后期金额均高于前期；这里只比较各源自身变化。相邻两日观测不足以判断长期趋势或干预效果。'}
    class Groups(ReceiptAuthor):
        def __init__(self, actions, choose, content=(), *, authorization_permissions='none'):
            grouped = any(name in {'compare_periods','curve_fitting'} for name, _ in actions)
            super().__init__(actions, (lambda row: bool(row.get('members')) or row['kind']=='artifact') if grouped else choose,
                ([{'purpose':'interpretation', 'text':analyses[scenario]}, *content] if grouped else content), authorization_permissions=authorization_permissions)
    class ExplanationReview(RemainingReview):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.review_texts.add(analyses[scenario])
    monkeypatch.setattr(original, 'ReceiptAuthor', Groups)
    monkeypatch.setattr(original, 'RemainingReview', ExplanationReview)
    _, _, answer, main, review = run_original(http_engine, tmp_path, scenario, authorization_permissions='all')
    assert review.wire[-1]['rendered_candidate']==answer['body']
    assert analyses[scenario] in answer['body']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert len(main.submissions[0]['products']) == {'M01':1, 'M02':1, 'M03':12}[scenario]
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')]
    if scenario=='M01':
        assert ACTION in answer['body']
        assert {k for k in claims[0]['value']} == {'amount','campaign_cost','net_contribution','orders','cost_per_order'}
    elif scenario=='M02':
        paths = {tuple(c['basis_refs'][0]['result_path']):c for c in claims}
        assert [p['y'] for p in paths['points',]['value']] == [.55,.42,.31,.24,.18,.13,.1]
        assert {f['family'] for f in paths['fits',]['value']} == {'exponential','power','logarithmic'}
        assert all(f['parameters'] and isinstance(f['r_squared'],float) for f in paths['fits',]['value'])
        assert all(s['x']==30 and s['status']=='unvalidated' for s in paths['scenarios',]['value'])
    else:
        assert len(answer['artifact_refs'])==6
        for i in range(1,7):
            c, = [c for c in claims if c['scope']['dataset']=='M03-source-'+str(i)]
            assert [c['value']['amount'][k] for k in ('period_a','period_b','diff','change_pct')] == [10*i,11*i,i,10]


def test_partial_six_source_explanation_is_completed_without_recomputing_facts_or_charts(http_engine, tmp_path, monkeypatch):
    """Named current neighbor; the sealed M03 matrix wording is unchanged."""
    from plotly.graph_objects import Figure
    from tests.test_shared_contract_normal_chains import _app, _events, _answer, _cold_refresh_answer
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
    monkeypatch.setattr(Figure,'to_image',lambda *a,**k: (_ for _ in ()).throw(OSError('HTML required')))
    names=['M03-source-'+str(i) for i in range(1,7)]
    matrix=json.loads(MATRIX.read_text('utf-8'))['scenario_inputs']['M03']
    why='另解释为什么相对变化一致而绝对变化不同。'
    stem,footer,annotations=matrix['prompts'][0].partition('\n分析文件: ')
    original=stem+'\n'+why+footer+annotations
    note='各源独立比较，短期观测不证明因果，未声明的单位保持未知。'
    explanation='相对增幅相同，绝对增量等于各自基数乘以该增幅，因此基数越高绝对增量越大。'
    start=comparison_registration(names,matrix['prompts'][0])
    start[1]['obligations'] += [{'kind':'interpretation','source_ref':{'message_ref':'$original_message','start':original.index(why),'end':original.index(why)+len(why)},'scope':{'datasets':names}}]
    actions=[start]+[('compare_periods',{'name':name,'date_col':'date','metrics':['amount'],
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}) for name in names]
    actions += [('create_chart',{'data':name,'chart_type':'line','x_col':'period','y_col':'amount','result_ref':'$comparison_result:'+name,
        'purpose':'evidence','scale_mode':'raw','title':name}) for name in names]
    first=ReceiptAuthor(actions,lambda row:row['kind']=='artifact',[{'purpose':'interpretation','text':note}], authorization_permissions='all')
    first.coalesce_tools={'compare_periods'}
    class MissingExplanation(RemainingReview):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            if system!=INSTRUCTIONS:return response
            view=self.wire[-1]
            assert explanation not in [part['text'] for part in view['parts'].values() if part['kind']=='text']
            assert sum(product['kind']=='artifact' for product in view['products'].values())==6
            value=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='request' and part.get('purpose')!='business_obligation':
                    value['decisions'][slot]={'disposition':'gap','reason':'事实与图均已交付，尚缺原问要求的基数解释。'}
            from data_agent.llm.client import Response
            return Response(text=json.dumps(value,ensure_ascii=False))
    reviewer=MissingExplanation(originals=[original],texts=[note],
        proposals=start[1]['obligations'], authorization_permissions='all')
    reviewer.review_titles.update(names)
    app,manager=_app(first,reviewer);sid='partial_composition_six'
    with app.test_client() as http:
        tickets={name:http.post('/api/upload',data={'file':(io.BytesIO(sealed_file(name+'.csv')),name+'.csv')},
            content_type='multipart/form-data').get_json() for name in names}
        first.tickets=tickets
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':original,'uploads':list(tickets.values())}))
        loop,saved,old=_answer(http,manager,sid,events)
        assert old['requirement_outcomes'][0]['status']=='partial' and len(old['artifact_refs'])==6
        old_claims=set(published_refs(old,'claim'))
        assert len(old_claims)==6
        for number in range(1,7):
            claim,=[claim for claim in old['source_snapshot']['claims'] if claim['id'] in old_claims
                and claim['scope']['dataset']=='M03-source-'+str(number)]
            metric=complete_comparison_metrics(claim,old['source_snapshot']['claims'])['amount']
            assert [metric[key] for key in ('period_a','period_b','diff','change_pct')]==[10*number,11*number,number,10]
            assert [metric['observation'][key]['source_rows'] for key in ('period_a','period_b')]==[1,1]
        ref=deepcopy(loop.context.analysis_state.accepted_answers[-1])
        old_path=http_engine[1].sessions_resolved/sid/ref['path'];old_bytes=old_path.read_bytes()
        chart_bytes={row['id']:(http_engine[1].sessions_resolved/sid/row['path']).read_bytes() for row in old['artifact_refs']}
        assert all(row['sha256']=='sha256:'+hashlib.sha256(chart_bytes[row['id']]).hexdigest() for row in old['artifact_refs'])
        before=deepcopy(loop.context.analysis_state.tool_receipts)
        follow=ReceiptAuthor([('continue_analysis',{})],lambda row:False,[{'purpose':'interpretation','text':explanation}], authorization_permissions='all')
        review=RemainingReview(originals=[original,matrix['prompts'][1]],texts=[explanation],
            proposals=start[1]['obligations'], authorization_permissions='all')
        review.authorization_permissions=('continue_analysis',)
        review.review_titles.update(names)
        loop.client,loop.auxiliary_llm_client=follow,review
        ev=_events(http.post('/api/chat',json={'session_id':sid,'message':matrix['prompts'][1]}))
        _,current_saved,answer=_answer(http,manager,sid,ev)
        assert len(review.wire)==1 and follow.submissions[-1]['products']==[]
        assert all(outcome['status']=='answered' for outcome in answer['requirement_outcomes']),answer['issues']
        assert explanation in answer['body']
        assert not set(published_refs(answer,'claim'))-old_claims
        prior,=[row for requirement in answer['source_snapshot']['requirements'] for row in requirement.get('prior_deliveries',())]
        assert prior['answer_id']==old['answer_id'] and set(prior['products']['claim'])==old_claims
        assert set(prior['products']['artifact'])==set(chart_bytes)
        assert not answer['artifact_refs'] and 'reply_id='+saved['reply_id'] in answer['body']
        assert loop.context.analysis_state.tool_receipts[:len(before)]==before
        assert [row['tool_name'] for row in loop.context.analysis_state.tool_receipts[len(before):]]==['continue_analysis']
        wire,=review.wire;history,=wire['historical_delivery']
        assert history['answer_id']==old['answer_id'] and history['text']==[note]
        assert len(history['products'])==12 and wire['current_candidate']['products']==[]
        assert wire['rendered_candidate']==answer['body']
        assert set(wire['unselected_evidence']).isdisjoint(product['source'] for product in wire['products'].values() if product['kind']=='claim')
        assert read_answer(sid,ref)==old and old_path.read_bytes()==old_bytes
        assert all((http_engine[1].sessions_resolved/sid/row['path']).read_bytes()==chart_bytes[row['id']] for row in old['artifact_refs'])
        _cold_refresh_answer(http_engine[1],sid,current_saved,answer)
        (tmp_path/'partial-continuation.json').write_text(json.dumps({'original_neighbor':original,
            'old':old,'new':answer,'wire':wire,'old_bytes_sha256':hashlib.sha256(old_bytes).hexdigest()},ensure_ascii=False),encoding='utf-8')


def test_original_illegal_replacements_first_feedback_then_one_legal_submission(engine, tmp_path):
    from pathlib import Path
    from zipfile import ZipFile
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication.contracts import encode
    base=Path('artifacts/n2-natural-20261109-r2')
    member='provider-requests/0010-response.json'
    raw=(base/'deferred-originals'/member).read_bytes()
    manifest=json.loads((base/'run-members.json').read_text('utf-8'))[member]
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==manifest['sha256'] and len(raw)==manifest['bytes']
    arguments=''.join(call.get('function',{}).get('arguments','') for chunk in json.loads(raw)
        for choice in chunk['choices'] for call in choice.get('delta',{}).get('tool_calls') or [])
    illegal=json.loads(arguments)
    loop,_=engine
    seed(loop)
    class FirstBad(ReceiptAuthor):
        sent=[]
        checked=False
        def chat(self,messages,system='',**kw):
            if self.checked and any(t['name']=='submit_answer' for t in kw.get('tools') or []):
                from data_agent.llm.client import Response,ToolCall
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                self.sent.append(deepcopy(messages))
                args={'content':deepcopy(self.terminal_content),'products':[slot for slot,row in model_product_slots(view).items() if self.choose(row)]}
                self.submissions.append(deepcopy(args))
                return Response(tool_calls=[ToolCall('legal_full_recovery','submit_answer',args)])
            response=super().chat(messages,system=system,**kw)
            self.sent.append(deepcopy(messages))
            for call in response.tool_calls:
                if call.name=='submit_answer' and not self.checked:
                    self.checked=True
                    call.arguments=deepcopy(illegal)
            return response
    main=FirstBad([('start_analysis',{'datasets':['orders']}),('describe_dataset',{'name':'orders','record_count':True})],
        lambda row:row.get('target',{}).get('statistic')=='rows',
        [{'purpose':'interpretation','text':'记录数是当前同来源范围的描述性结果。'}], authorization_permissions='all')
    review=RemainingReview(authorization_permissions='all')
    loop.client,loop.auxiliary_llm_client=main,review
    review.review_originals.add('报告orders记录数并解释口径。')
    review.review_texts.update(['记录数是当前同来源范围的描述性结果。'])
    declare_review_original(loop,original='报告orders记录数并解释口径。')
    loop.run_turn_structured('报告orders记录数并解释口径。')
    assert main.checked and not main.errors,main.errors
    answer=loop._accepted_answer
    assert answer and all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert len(review.wire)==1 and len(main.submissions)==2
    def paths(value):
        if isinstance(value,str):
            try:yield from paths(json.loads(value))
            except (ValueError,TypeError):pass
        elif isinstance(value,dict):
            if 'path' in value:yield value['path']
            for child in value.values():yield from paths(child)
        elif isinstance(value,list):
            for child in value:yield from paths(child)
    errors=list(paths(main.sent))
    assert ['replacements',0,'part_id'] in errors and ['replacements',1] in errors
    from data_agent.agent.publication.turns import terminal_recovery_checkpoint
    assert terminal_recovery_checkpoint(loop)['used'] is True
    (tmp_path/'b-first-structure.json').write_text(encode({'answer':answer,'sent':main.sent,'sealed_response_sha256':manifest['sha256']}),encoding='utf-8')
