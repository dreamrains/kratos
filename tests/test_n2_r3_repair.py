from tests.support.publication_inputs import persist_original_data
"""Independent grade/continuation boundaries and sealed-feedback local replays.

Fixed semantic decisions prove dispatch/consumption, never natural detection.
"""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_n2_publication_simplification import ReceiptAuthor, sealed_file
from tests.test_n2_request_delivery import RemainingReview


def restore_sealed_r3_session(cfg):
    """Materialize only the captured session as independent immutable test input."""
    from zipfile import ZipFile
    base=Path('artifacts/n2-natural-20261110-r3')
    manifest=json.loads((base/'natural-run-manifest.json').read_text('utf-8'))
    prefix='tmp/n2-real-1110-r3a/sessions/992d3925939e/'
    root=(cfg.sessions_resolved/'992d3925939e').resolve()
    rows=[row for row in manifest['members'] if row['path'].startswith(prefix)]
    assert len(rows)==153
    with ZipFile(base/'natural-run.zip') as archive:
        for row in rows:
            raw=archive.read(row['path'])
            assert len(raw)==row['bytes'] and hashlib.sha256(raw).hexdigest()==row['sha256']
            target=(root/row['path'][len(prefix):]).resolve()
            assert target.is_relative_to(root) and not target.exists()
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
    return root


@pytest.mark.parametrize('grade', [None, 'exploratory', 'result_bound'])
def test_same_grade_owner_controls_catalogue_selection_fallback_and_closed_completion(grade):
    from data_agent.agent.publication.deliveries import catalogue, formal_product_owners, product_admissions
    from tests.support.publication_runtime import candidate_products
    from data_agent.agent.publication.presentation_scope import mechanical_settlements
    target={'tool':'create_chart','dataset':'source','parameters':{},'receipt_id':'original',
            'data_identities':{'source':{'version_id':'same'}}}
    if grade is not None:
        target['chart_binding']={'publication_level':grade}
    artifact={'id':'chart','type':'chart','target':target}
    req={'id':'r','text':'展示来源图表','source_request':'展示来源图表','withdrawn':False,
         'claim_ids':[],'artifact_ids':['chart'],'effect_ids':[],'necessary_scope':{'closed':True}}
    before=deepcopy(artifact); available={'claim':{},'artifact':{'chart':artifact},'effect':{}}
    row,=catalogue([], [artifact])
    selected=candidate_products([req],available)
    admissions = product_admissions([req], available)
    normal = formal_product_owners(admissions, selected={('artifact', 'chart'): ['r']})
    fallback = formal_product_owners(admissions)
    settled,pending=mechanical_settlements(req,[],{'chart'},artifacts=[artifact])
    assert settled==[] and pending, 'A bare closed flag has no confirmed original coverage.'
    req['obligation_origins']=[{'source':{'start':0,'end':len(req['source_request'])},'closed_source':True}]
    settled,pending=mechanical_settlements(req,[],{'chart'},artifacts=[artifact])
    assert bool(row['completion_gap']) == (grade!='result_bound')
    assert bool(selected)==bool(normal)==bool(fallback)==bool(settled)==(grade=='result_bound')
    assert bool(pending)==(grade!='result_bound') and artifact==before


def chart_actions(purpose):
    return [('tool_search',{'keyword':'create_chart'}),('start_analysis',{'datasets':['orders']}),
        ('compare_periods',{'name':'orders','date_col':'day','metrics':['amount'],
            'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}),
        ('create_chart',{'data':'orders','chart_type':'bar','x_col':'period' if purpose=='evidence' else 'day','y_col':'amount',
            **({'result_ref':'$comparison_result:orders'} if purpose=='evidence' else {}),
            'purpose':purpose,'title':'原两日金额','scale_mode':'raw'})]


def two_days(loop):
    import pandas as pd
    persist_original_data(loop,'orders',pd.DataFrame({'day':pd.to_datetime(['2026-09-01','2026-09-02']),
                                                    'amount':[10.,11.]}))
    from tests.test_native_business_contracts import seed
    seed(loop)


@pytest.mark.parametrize('purpose',['exploratory','evidence'])
@pytest.mark.parametrize('review_available',[True,False])
def test_actual_bar_receipt_keeps_grade_in_normal_and_review_unavailable_consumers(engine,monkeypatch,purpose,review_available):
    from plotly.graph_objects import Figure
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.llm.client import Response
    loop,cfg=engine;two_days(loop)
    monkeypatch.setattr(Figure,'to_image',lambda *a,**k: (_ for _ in ()).throw(OSError('Optional PNG unavailable')))
    main=ReceiptAuthor(chart_actions(purpose),lambda r: bool(r.get('members')) or r['kind']=='artifact',
        [{'purpose':'limitation','text':'仅比较当前两个单日观测，单位未知；不作因果或预测验证。'}], authorization_permissions='all')
    main.batch_actions=True
    class Review(RemainingReview):
        def chat(self,messages,system='',**kw):
            if system!=INSTRUCTIONS:return super().chat(messages,system=system,**kw)
            if not review_available:raise TimeoutError('local unavailable review; no retry')
            response=super().chat(messages,system=system,**kw)
            q=self.wire[-1]; charts=[p for p in q['products'].values() if p['kind']=='artifact']
            assert len(charts)==(1 if purpose=='evidence' else 0)
            if purpose=='evidence':assert charts[0]['publication_level']=='result_bound'
            else:
                assert len(q['unpublished_artifacts'])==1
                raw=json.loads(response.text)
                for slot,p in q['parts'].items():
                    if p['kind']=='request':raw['decisions'][slot]={'disposition':'gap','reason':'原问要求正式图，现有探索图未完成该义务。'}
                return Response(text=json.dumps(raw,ensure_ascii=False))
            return response
    review=Review(authorization_permissions='all');loop.client,loop.auxiliary_llm_client=main,review
    review.review_titles.add('原两日金额')
    review.review_originals.add('分别比较两日原金额并展示正式图，写明边界。')
    review.review_texts.update(['仅比较当前两个单日观测，单位未知；不作因果或预测验证。'])
    declare_review_original(loop,original='分别比较两日原金额并展示正式图，写明边界。')
    events=list(loop.stream_turn('分别比较两日原金额并展示正式图，写明边界。'))
    assert not main.errors
    assert not [e for e in events if e['type']=='error'], {'events':events,'calls':main.calls}
    state=loop.context.analysis_state;chart,=[r for r in state.tool_receipts if r['tool_name']=='create_chart']
    data=json.loads((cfg.sessions_resolved/loop.session_id/chart['detail_ref']['path']).read_bytes())
    assert data['chart_metadata_ref'] and data['chart_metadata_sha256']
    assert data['publication_level']==('result_bound' if purpose=='evidence' else 'exploratory')
    metadata=json.loads((cfg.sessions_resolved/loop.session_id/data['chart_metadata_ref']).read_bytes())
    assert metadata['purpose']==purpose
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert len(answer['artifact_refs'])==int(purpose=='evidence' and review_available)
    if purpose=='evidence' and not review_available:
        assert any(t['kind']=='artifact' and t['disposition']=='unassessed' for t in answer['render_trace'])
    if purpose=='evidence' and review_available:assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    else:assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert ('不作因果或预测验证' in answer['body']) == review_available
    assert len([r for r in state.tool_receipts if r['tool_name']=='compare_periods'])==1
    assert any(p.suffix=='.html' for p in (cfg.sessions_resolved/loop.session_id/'charts').iterdir())


def test_real_method_feedback_is_corrected_without_a_host_word_filter_or_new_review(engine):
    from io import StringIO
    import numpy as np
    import pandas as pd
    from data_agent.agent.publication.contracts import METHOD_SCOPE_GUIDANCE
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    from zipfile import ZipFile
    sealed=Path('artifacts/n2-natural-20261110-r3')
    manifest=json.loads((sealed/'natural-run-manifest.json').read_bytes())
    member='tmp/n2-real-1110-r3a/provider-requests/0006-response.json'
    with ZipFile(sealed/'natural-run.zip') as z:original=z.read(member)
    assert hashlib.sha256(original).hexdigest()==next(r['sha256'] for r in manifest['members'] if r['path']==member)
    # Original legal feedback is retained as failed semantics, not relabelled.
    raw=json.loads(json.loads(original)['choices'][0]['message']['content'])
    failed=next(p['fixed_text'] for p in raw['decisions'].values() if 'fixed_text' in p
                and '不适用任何趋势方法' in p['fixed_text'])
    csv=sealed_file('M01-sales.csv');frame=pd.read_csv(StringIO(csv.decode('utf8')))
    y=frame['amount'].to_numpy(dtype=float);x=np.arange(len(y),dtype=float)
    denominator=float(((x-x.mean())**2).sum());slope=float(((x-x.mean())*(y-y.mean())).sum()/denominator)
    assert denominator==143. and slope==0. and float(y.mean())==10.
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':y}))
    good='描述性计算与统计推断的前提应分别核对；序列未变化并不排除描述性趋势计算。本次未执行趋势模型，不能宣称已完成趋势推断或外推验证。'
    main=ReceiptAuthor([('start_analysis',{'datasets':['orders']}),('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})],
        lambda r:r.get('target',{}).get('statistic') in {'rows','sum'},[{'purpose':'conditional_action','text':'当前常数序列不适用任何趋势方法。'}], authorization_permissions='all')
    class Review(RemainingReview):
        def chat(self,messages,system='',**kw):
            response=super().chat(messages,system=system,**kw)
            if system!=INSTRUCTIONS:return response
            assert METHOD_SCOPE_GUIDANCE in system
            q=self.wire[-1];raw=json.loads(response.text)
            for slot,p in q['parts'].items():
                if p['kind']=='text':raw['decisions'][slot]={'disposition':'fix','fixed_text':good,'reason':'一种推断前提不能扩成所有描述方法禁用。'}
            return Response(text=json.dumps(raw,ensure_ascii=False))
    review=Review(authorization_permissions='all');loop.client,loop.auxiliary_llm_client=main,review
    review.review_originals.add('报告记录数与金额合计，说明可做分析的条件和边界。')
    review.review_texts.update(['当前常数序列不适用任何趋势方法。'])
    declare_review_original(loop,original='报告记录数与金额合计，说明可做分析的条件和边界。')
    loop.run_turn_structured('报告记录数与金额合计，说明可做分析的条件和边界。')
    assert not main.errors and len(review.wire)==1
    assert all(METHOD_SCOPE_GUIDANCE in v['model_view_instruction'] for v in main.views)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert good in answer['body'] and failed not in answer['body']
    assert '不适用任何趋势方法' not in answer['body']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])


def test_commit_rechecks_exact_grade_metadata_after_the_single_review(engine,monkeypatch):
    from plotly.graph_objects import Figure
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    loop,cfg=engine;two_days(loop)
    monkeypatch.setattr(Figure,'to_image',lambda *a,**k: (_ for _ in ()).throw(OSError('Optional PNG unavailable')))
    main=ReceiptAuthor(chart_actions('evidence'),lambda r:bool(r.get('members')) or r['kind']=='artifact', authorization_permissions='all')
    main.batch_actions=True
    class Change(RemainingReview):
        def chat(self,messages,system='',**kw):
            response=super().chat(messages,system=system,**kw)
            if system==INSTRUCTIONS:
                metadata,=(cfg.sessions_resolved/loop.session_id/'charts').glob('*.json')
                self.original=metadata.read_bytes();p=json.loads(self.original);p['publication_level']='exploratory'
                metadata.write_text(json.dumps(p,ensure_ascii=False),encoding='utf8')
            return response
    review=Change(authorization_permissions='all');loop.client,loop.auxiliary_llm_client=main,review
    review.review_titles.add('原两日金额')
    review.review_originals.add('比较两日原金额并展示正式图。')
    declare_review_original(loop,original='比较两日原金额并展示正式图。')
    events=list(loop.stream_turn('比较两日原金额并展示正式图。'))
    assert len(review.wire)==1 and review.original
    from data_agent.agent.publication.accepted_answers import read_answer
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert answer['audit_status']=='unavailable' and not answer['artifact_refs']
    assert all(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert any(i['code']=='publication_product_invalidated' for i in answer['issues'])
    assert '| 10.0 | 11.0 | 1.0 | 10.0%' in answer['body']  # Independent valid result survives.
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='create_chart'])==1


def test_sealed_r3_relocation_cannot_borrow_old_permission_or_answered_state(http_engine,monkeypatch):
    from zipfile import ZipFile
    from plotly.graph_objects import Figure
    from tests.test_shared_contract_normal_chains import _app, _events, _answer
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    _,cfg=http_engine;sid='992d3925939e'
    base=Path('artifacts/n2-natural-20261110-r3')
    root=restore_sealed_r3_session(cfg)
    original={p.name:p.read_bytes() for p in (root/'analyses').glob('answer_*.json')}
    assert len(original)==2
    monkeypatch.setattr(Figure,'to_image',lambda *a,**k: (_ for _ in ()).throw(OSError('Optional PNG unavailable')))
    main=ReceiptAuthor([('continue_analysis',{})],lambda r:bool(r.get('members')),
        [{'purpose':'limitation','text':'保留原六源事实，尚缺少可核的正式图表，不能宣称原问完整完成。'}], authorization_permissions='all')
    class Gap(RemainingReview):
        def chat(self,messages,system='',**kw):
            response=super().chat(messages,system=system,**kw)
            if system==INSTRUCTIONS:
                q=self.wire[-1];assert not any(p['kind']=='artifact' for p in q['products'].values())
                raw=json.loads(response.text)
                for slot,p in q['parts'].items():
                    if p['kind']=='request':raw['decisions'][slot]={'disposition':'gap','reason':'旧六探索图不能完成原六正式图义务。'}
                return Response(text=json.dumps(raw,ensure_ascii=False))
            return response
    reviewer=Gap(authorization_permissions='all')
    with ZipFile(base/'natural-run.zip') as archive:
        captured=json.loads(archive.read('tmp/n2-real-1110-r3a/sessions/'+sid+'/analysis_state.json'))
    reviewer.review_originals.update(row['original_text'] for row in captured['answer_requirements']
        if row.get('request_root'))
    reviewer.authorization_permissions=('continue_analysis',)
    reviewer.authorization_source_refs=()
    app,manager=_app(main,reviewer)
    with app.test_client() as http:
        refresh=http.get('/api/sessions/'+sid);assert refresh.status_code==200
        loop=manager.get_or_create(session_id=sid)
        # The original false-completion objects stay readable and immutable.
        for ref in loop.context.analysis_state.accepted_answers:
            assert read_answer(sid,ref)['answer_id']==ref['answer_id']
        before=deepcopy(loop.context.analysis_state.tool_receipts)
        prior_roots={r['id'] for r in loop.context.analysis_state.answer_requirements if r.get('request_root')}
        reviewer.review_originals.add('好的，继续。')
        reviewer.review_texts.update(['保留原六源事实，尚缺少可核的正式图表，不能宣称原问完整完成。'])
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':'好的，继续。'}))
        assert not main.errors,main.errors
        _,_,answer=_answer(http,manager,sid,events)
        assert reviewer.wire and any(o['status']!='answered' for o in answer['requirement_outcomes'])
        assert not answer['artifact_refs']
        assert loop.context.analysis_state.tool_receipts[:len(before)]==before
        assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts[len(before):]]==['continue_analysis']
        # Moving storage without migrating every original permission proof is
        # not an unchanged-source continuation. The boundary must reject it.
        assert not answer['source_snapshot']['claims']
        outcomes={o['requirement_id']:o['status'] for o in answer['requirement_outcomes']}
        assert all(outcomes[rid]=='failed' for rid in prior_roots)
        captured_roots=[r for r in captured['answer_requirements'] if r.get('request_root')]
        assert {r['id'] for r in captured_roots}==prior_roots
        assert all(set(r['source_data_identities'])=={f'M03-source-{i}' for i in range(1,7)}
                   for r in captured_roots)
        # The legacy receipts have no current C14 owner. Their private old
        # snapshot cannot fabricate a current failed-product descriptor.
        assert all(not r.get('gap_context',{}).get('products')
                   for r in answer['source_snapshot']['requirements'] if r['id'] in prior_roots)
    assert all((root/'analyses'/name).read_bytes()==raw for name,raw in original.items())


def test_sealed_r3_same_schema_answer_remains_exact_read_only_data(engine, monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import SCHEMA, ContractError
    _, cfg = engine
    sid='992d3925939e'
    root=restore_sealed_r3_session(cfg)
    before = {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
              for p in root.rglob('*') if p.is_file()}
    state = json.loads((root / 'analysis_state.json').read_bytes())
    reference = state['accepted_answers'][0]
    original = json.loads((root / reference['path']).read_bytes())
    assert original['schema'] == SCHEMA
    assert read_answer(sid, reference) == original
    assert before == {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in root.rglob('*') if p.is_file()}
