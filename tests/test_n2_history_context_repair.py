"""Real original negative cases. Fixed gap is a stimulus, not a semantic pass oracle."""
from pathlib import Path
import hashlib,json
import pytest
from tests.test_trusted_publication_semantics import engine

@pytest.mark.parametrize('mode',['unavailable','explicit_gap','checked_history'])
def test_original_revoked_charts_cannot_carry_old_complete_delivery_prose(engine,monkeypatch,tmp_path,mode):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.runtime import read_answer
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import PublicationService
    from data_agent.agent.publication.contracts import PreparedDraft,SCHEMA,encode,digest
    from data_agent.agent.publication.audit import AuditSubmission,decision_slots
    from tests.test_shared_contract_normal_chains import _app
    from zipfile import ZipFile
    _,cfg=engine;f=json.loads(Path('artifacts/n2-natural-20261110-r3/freeze.json').read_bytes());sid='992d3925939e'
    monkeypatch.setattr(cfg,'sessions_dir',Path(f['sessions_dir']));monkeypatch.setattr(cfg,'workspace_dir',Path(f['workspace_dir']))
    root=cfg.sessions_resolved/sid
    before={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
    app,manager=_app(object(),object());loop=manager.get_or_create(session_id=sid)
    seen=[]
    def gap(request):
        decisions={}
        # Independent annotation of the actual original paragraph s18p0:
        # its base-effect relation remains true with the unchanged six facts;
        # the original completion paragraph s19p0 depends on missing charts.
        relation=next(t for t in original['render_trace'] if t['part_id']=='s18p0')
        for slot,part in decision_slots(request).items():
            keep=mode=='checked_history' and part['kind']=='text' and part['text']==relation['rendered_text']
            decisions[slot]={'disposition':'accept' if keep else 'gap' if part['kind']=='request' else 'drop',
                             'reason':'原六源事实支持该段基数关系；图表完成声明不成立。' if keep else '缺少正式图，未核旧段不发表。'}
        seen.append({'request':request,'decisions':decisions})
        return AuditSubmission(digest(encode(request)),encode({'command':'submit_review','decisions':decisions}))
    with use_agent_context(loop.context):
        old=[read_answer(sid,ref) for ref in loop.context.analysis_state.accepted_answers]
        original=max(old,key=lambda a:len(a['body']))
        # Verify the exact observed historical AA, not a simplified substitute.
        member='tmp/n2-real-1110-r3a/sessions/'+sid+'/'+next(r['path'] for r in loop.context.analysis_state.accepted_answers if r['answer_id']==original['answer_id'])
        with ZipFile('artifacts/n2-natural-20261110-r3/natural-run.zip') as z:sealed=z.read(member)
        assert json.loads(sealed)==original
        stale=next(t for t in original['render_trace'] if t['kind']=='text' and t.get('part_id')=='s19p0')
        assert len(stale['claim_refs'])==72 and '独立图表均已随本答案交付' in stale['rendered_text']
        loop._publication_turn_id=old[-1]['turn_id'];snapshot=snapshot_for_turn(loop,_save=False)
        draft=PreparedDraft(encode({'schema':SCHEMA,'sections':[],'submission_trace':[]}),snapshot.digest)
        answer=PublicationService(snapshot,auditor=None if mode=='unavailable' else gap).publish(draft).as_dict()
    assert not answer['artifact_refs']
    assert stale['rendered_text'] not in answer['body']
    assert not any(t.get('semantic_reviewed') and t.get('prior_part_id')=='s19p0' for t in answer['render_trace'])
    assert all(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert '| 10.0 | 11.0 | 1.0 | 10.0%' in answer['body']
    assert '| 60.0 | 66.0 | 6.0 | 10.0%' in answer['body']
    assert len(seen)==(mode!='unavailable')
    if mode=='checked_history':
        assert next(t['rendered_text'] for t in original['render_trace'] if t['part_id']=='s18p0') in answer['body']
        assert any(t.get('prior_part_id')=='s18p0' and t.get('semantic_reviewed') for t in answer['render_trace'])
    if seen:
        assert any(p['part_id'].startswith('prior:') for p in seen[0]['request']['parts'])
    assert before=={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
    (tmp_path/'original-prose-consumption.json').write_text(json.dumps({'mode':mode,'old':original['answer_id'],'new':answer,'review':seen,'original153_unchanged':True},ensure_ascii=False),encoding='utf8')

def test_actual_whole_comparison_does_not_repeat_common_unit(engine,tmp_path):
    from data_agent.agent.publication.renderer import Renderer
    base=Path('artifacts/n2-content-validity-review-20261110-r1/r4-M03-first-AA.json')
    answer=json.loads(base.read_bytes());byid={c['id']:c for c in answer['source_snapshot']['claims']}
    selected=[byid[t['ref']] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
    assert len(selected)==6 and all(c['unit'] is None for c in selected)
    r=Renderer();r.bind_products(selected)
    for c in selected:r.add_claim(c,context=list(byid.values()),part_id=c['id'],ref=c['id'],requirement_ids=['original'])
    assert r.body.count('未声明的单位保持未知。')==1
    assert '单位未知' not in r.body
    for c in selected:assert r.body.count('来源与口径：'+c['scope']['dataset']+'；')==1
    (tmp_path/'whole-table.md').write_text(r.body,encoding='utf8')


@pytest.mark.parametrize('history_part',['s18p0','s19p0'])
@pytest.mark.parametrize('readback',[False,True])
def test_explicit_context_question_reads_exact_original_and_requires_real_analysis(engine,tmp_path,history_part,readback):
    """Original real prose is input; independent source arithmetic is the oracle.

    s18 is a correct base-effect explanation. s19 only asserts delivery, and
    cannot answer the new why-question even if all old facts were delivered.
    No fixed blanket-accept reviewer participates in either case.
    """
    from copy import deepcopy
    import io
    import pandas as pd
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.test_n2_publication_simplification import ReceiptAuthor,comparison,sealed_file
    from tests.test_n2_request_delivery import RemainingReview
    loop,cfg=engine
    original=json.loads(Path('tmp/n2-real-1110-r3a/sessions/992d3925939e/analyses/answer_da9799b2ec019aca65c37e28.json').read_bytes())
    prose={t['part_id']:t['rendered_text'] for t in original['render_trace'] if t['kind']=='text'}
    names=['M03-source-'+str(i) for i in range(1,7)]
    for i,name in enumerate(names,1):
        frame=pd.read_csv(io.BytesIO(sealed_file(name+'.csv')))
        # Independent arithmetic, using the real sealed CSV, not AA claims.
        assert frame['amount'].tolist()==[10*i,11*i]
        assert (frame.amount.iloc[1]-frame.amount.iloc[0])/frame.amount.iloc[0]==pytest.approx(.1)
        frame['date']=pd.to_datetime(frame['date'])
        loop.context.workspace.add(name,frame)
        loop.context.workspace.persist_dataset(loop.session_id,name)
        from data_agent.tools.data_io import _record_trust_workflow
        _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset=name,
            df=frame,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    loop.context.workspace.save_meta(loop.session_id)
    class Review(RemainingReview):
        follow=False
        def chat(self,messages,system='',**kw):
            if system!=INSTRUCTIONS:return super().chat(messages,system=system,**kw)
            q=json.loads(messages[-1]['content']);self.wire.append(q)
            texts=[p['text'] for p in q['parts'].values() if p['kind']=='text']
            if not self.follow:
                assert not texts and len(q['products'])==6
                complete=True
            else:
                assert texts==[prose[history_part]]
                # This case annotation was made against the raw six sources:
                # equal relative change and growing absolute changes are true;
                # a delivery certificate does not explain that relationship.
                complete=history_part=='s18p0'
            decisions={slot:{'disposition':'accept' if complete else 'gap',
                'reason':'六源原始数值独立验算支持基数解释。' if self.follow and complete else
                         '请求只要求六源原表，六个真实完整产品均已选择。' if complete else
                         '旧交付声明不回答当前基数关系问题，且旧文图表声明没有当前依据。'}
                for slot,p in q['parts'].items()}
            return Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
    actions=[('start_analysis',{'datasets':names})]+[('compare_periods',{'name':n,'date_col':'date','metrics':['amount'],
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}) for n in names]
    first=ReceiptAuthor(actions,comparison);review=Review()
    loop.client,loop.auxiliary_llm_client=first,review
    loop.run_turn_structured('分别完整列出六来源两日金额、变化和记录数，本轮只要事实表。')
    ref=deepcopy(loop.context.analysis_state.accepted_answers[-1]);old=read_answer(loop.session_id,ref)
    assert not first.errors and all(o['status']=='answered' for o in old['requirement_outcomes'])
    before=(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
    if readback:
        bare=ReceiptAuthor([('continue_analysis',{})],lambda p:False)
        bare.authorization_permissions=('continue_analysis',)
        loop.client=bare
        loop.run_turn_structured('好的，继续。')
        inherited=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert all(o['status']=='answered' for o in inherited['requirement_outcomes'])
        assert len(review.wire) == 2
        old_delivery, = review.wire[-1]['historical_delivery']
        assert old_delivery['answer_id'] == ref['answer_id'] and len(old_delivery['products']) == 6
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    class ContextAuthor(ReceiptAuthor):
        read=False
        def __init__(self):
            super().__init__([('continue_analysis',{})],lambda p:False,
                [{'purpose':'interpretation','text':prose[history_part]}])
            self.authorization_permissions=('read_file','continue_analysis')
            self.expected_root_kind='explanation';self.pages=[]
        def chat(self,messages,system='',**kw):
            if '</accepted_answer_contract>\n' in system and not self.read:
                from tests.support.review_observation import read_selected_answer
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                slot=next(s for s,aid in view['answer_slots'].items() if aid==old['answer_id'])
                response,public=read_selected_answer(self,messages,view,slot,kw.get('tools'),
                    page_batch=48,source_view=True,scope='turn')
                self.pages=sorted([p for pages in self.read_original_pages.values() for p in pages.values()],key=lambda p:p['offset'])
                if response:return response
                assert public['body']==old['body']
                self.read=True
            return super().chat(messages,system=system,**kw)
    follow=ContextAuthor();review.follow=True;loop.client=follow
    result=loop.run_turn_structured('基于刚才六来源结果，解释为什么相对变化一致而绝对变化不同，不要只回原答链接，也不要重复计算。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert not follow.errors and follow.read and follow.pages, {'result':result,'errors':follow.errors}
    assert not any(v.get('model_view_issue') for v in follow.views)
    assert all(not v['product_slots'] for v in follow.views)
    published={t['ref'] for t in old['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert set(row[0] for row in follow.views[-1]['claims'])==published
    assert {r['claim_id'] for r in follow.views[-1]['answer_references'].values() if r.get('claim_id')}==published
    assert follow.pages[-1]['next_offset'] is None
    new_receipts=loop.context.analysis_state.tool_receipts[len(receipts):]
    assert new_receipts and all(r['tool_name'] in {'read_file','continue_analysis'} for r in new_receipts)
    assert sum(r['tool_name']=='continue_analysis' for r in new_receipts)==1
    assert len(review.wire) == 2 + int(readback)
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])==(history_part=='s18p0')
    assert (prose[history_part] in answer['body'])==(history_part=='s18p0')
    assert (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==before
    saved=load_session(loop.session_id)
    message=next(m for m in saved['messages'] if m.get('answer_ref',{}).get('answer_id')==answer['answer_id'])
    assert message['content']==answer['body']
    exported=export_assistant_reply(loop.session_id,format='markdown',reply_id=message['reply_id'],include_charts=False)
    assert not exported.get('error'),exported
    (tmp_path/'context-real-prose.json').write_text(json.dumps({'historical_part':history_part,
        'first':old,'follow':answer,'pages':follow.pages,'review':review.wire,'new_receipts':new_receipts},ensure_ascii=False),encoding='utf8')


def test_actual_browser_third_turn_frame_keeps_old_evidence_out_of_new_delivery_slots(engine,monkeypatch,tmp_path):
    """Replay the actual failing predispatch request, with no semantic author."""
    from data_agent.agent.context import use_agent_context
    import data_agent.agent.publication.runtime as runtime
    from tests.test_shared_contract_normal_chains import _app
    case=json.loads(Path('artifacts/n2-publication-simplification-20261110-r5/browser03-capacity-counterexample.json').read_bytes())
    raw=Path(case['actual_source_frame']).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==case['frame_sha256']
    captured=json.loads(raw)['request'];_,cfg=engine
    base=Path('tmp/n2-r5-browser03')
    monkeypatch.setattr(cfg,'sessions_dir',base/'sessions');monkeypatch.setattr(cfg,'workspace_dir',base/'workspace')
    root=cfg.sessions_resolved/'n2_r5_live_m03'
    before={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
    app,manager=_app(object(),object());loop=manager.get_or_create(session_id=root.name)
    loop.messages=captured['messages']
    loop._publication_turn_id=case['actual_answer']['turn_id']
    # Layout-only replay of the already observed physical tool envelope. A
    # closed turn has no live execution budget; this neither reconstructs that
    # budget nor proves new tool admission, and executes no tool/model call.
    monkeypatch.setattr(loop,'_tools_for_current_round',lambda:captured['tools'])
    snapshot=runtime.snapshot_for_turn
    monkeypatch.setattr(runtime,'snapshot_for_turn',lambda l,**kw:snapshot(l,**dict(kw,_save=False)))
    with use_agent_context(loop.context):
        result=runtime.publication_prompt(loop)
        view=json.loads(result.split('</accepted_answer_contract>\n',1)[1])
    assert not view.get('model_view_issue'),view.get('model_view_issue')
    assert view['product_slots']=={}
    assert len(view['read_answer_sources'])==1 and len(view['claims'])==6
    ids={row[0] for row in view['claims']}
    assert {row['claim_id'] for row in view['answer_references'].values() if row.get('claim_id')}==ids
    assert before=={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
    (tmp_path/'actual-browser-frame-after.json').write_text(json.dumps(view,ensure_ascii=False),encoding='utf8')
