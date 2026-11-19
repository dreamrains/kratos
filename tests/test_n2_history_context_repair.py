"""Real original negative cases. Fixed gap is a stimulus, not a semantic pass oracle."""
from copy import deepcopy
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_n2_publication_simplification import MATRIX, ReceiptAuthor, comparison, sealed_file

@pytest.mark.parametrize('mode',['unavailable','explicit_gap','checked_history'])
def test_original_revoked_charts_cannot_carry_old_complete_delivery_prose(engine,monkeypatch,tmp_path,mode):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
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
    # Whole-answer replay is retired: an empty draft re-renders no historical
    # table, and a replayed AA never resurrects its paragraphs by itself.
    assert not any(t.get('prior_part_id') for t in answer['render_trace'])
    assert '| 10.0 | 11.0 | 1.0 | 10.0%' not in answer['body']
    assert '| 60.0 | 66.0 | 6.0 | 10.0%' not in answer['body']
    # The historical answer stays readable on its own terms.
    from data_agent.agent.publication.renderer import Renderer
    claims_by_id={c['id']:c for c in original['source_snapshot']['claims']}
    historical=[claims_by_id[t['ref']] for t in original['render_trace']
                if t['kind']=='claim' and t['disposition']=='accepted']
    rendered=Renderer();rendered.bind_products(historical)
    for claim in historical:
        rendered.add_claim(claim,context=list(claims_by_id.values()),part_id=claim['id'],
                           ref=claim['id'],requirement_ids=['original'])
    assert '| 10.0 | 11.0 |' in rendered.body and '| 60.0 | 66.0 |' in rendered.body, rendered.body
    assert len(seen)<=(mode!='unavailable')
    if mode=='checked_history':
        relation=next(t['rendered_text'] for t in original['render_trace'] if t['part_id']=='s18p0')
        assert relation not in answer['body']
    if seen:
        assert not any(p['part_id'].startswith('prior:') for p in seen[0]['request']['parts'])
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
    # The shared window is stated once, names every source, and every source
    # keeps its own scope line and its own result table.
    shared='共同比较窗口（适用于：'
    assert r.body.count(shared)==1, r.body
    covered=r.body.split(shared,1)[1].split('）：',1)[0]
    assert sorted(covered.split('、'))==sorted(c['scope']['dataset'] for c in selected)
    for c in selected:
        dataset=c['scope']['dataset']
        assert r.body.count('来源与口径：'+dataset)==1, dataset
        exact=c['value']['amount']['exact_aggregates']
        assert f"| {exact['period_a']:.1f} | {exact['period_b']:.1f} | {exact['diff']:.1f} |" in r.body, dataset
    (tmp_path/'whole-table.md').write_text(r.body,encoding='utf8')


def _first_six_source_answer(http, manager, author, sid, prompt):
    from tests.test_shared_contract_normal_chains import _answer, _events

    for index in range(1, 7):
        name = f'M03-source-{index}'
        filename = name + '.csv'
        raw = sealed_file(filename)
        amounts = [int(row['amount']) for row in csv.DictReader(io.StringIO(raw.decode()))]
        assert amounts == [10 * index, 11 * index]
        assert (amounts[1] - amounts[0]) / amounts[0] == pytest.approx(.1)
        upload = http.post('/api/upload', data={'file': (io.BytesIO(raw), filename)})
        assert upload.status_code == 200
        ticket = upload.get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        author.tickets[name] = ticket
    events = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompt,
                                                 'uploads': list(author.tickets.values())}))
    assert not author.errors
    loop, reply, answer = _answer(http, manager, sid, events)
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    published = {row['ref'] for row in answer['render_trace']
                 if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
    products = {c['scope']['dataset']: c for c in answer['source_snapshot']['claims'] if c['id'] in published}
    from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
    assert len(products) == len(published) == 6
    for i in range(1, 7):
        metric = complete_comparison_metrics(products[f'M03-source-{i}'], answer['source_snapshot']['claims'])['amount']
        assert [metric[k] for k in ('period_a', 'period_b', 'diff', 'change_pct')] == [10 * i, 11 * i, i, 10.]
        assert [metric['observation'][k]['source_rows'] for k in ('period_a', 'period_b')] == [1, 1]
    return loop, reply['answer_ref'], answer


def _six_source_author(*, charts, prompt=None):
    names = [f'M03-source-{i}' for i in range(1, 7)]
    # The structured field states the chart decision even when it declines.
    proposal = None
    if charts and prompt:
        proposal = {'comparison_text': prompt.partition('。')[0] + '。',
                    'chart_text': prompt.rsplit('\n', 1)[-1]}
    actions = [('start_analysis', {'datasets': names, 'comparison_charts': proposal})]
    actions.extend(('compare_periods', {'name': name, 'date_col': 'date', 'metrics': ['amount'],
        'period_a': '2026-09-01~2026-09-01', 'period_b': '2026-09-02~2026-09-02'}) for name in names)
    if charts:
        actions.extend(('create_chart', {'data': name, 'chart_type': 'line', 'x_col': 'date', 'y_col': 'amount',
            'purpose': 'evidence', 'scale_mode': 'raw', 'title': name}) for name in names)
    author = ReceiptAuthor(actions, lambda row: comparison(row) or charts and row['kind'] == 'artifact')
    author.coalesce_tools = {'compare_periods', 'create_chart'} if charts else {'compare_periods'}
    return author


class _ContextAuthor(ReceiptAuthor):
    def __init__(self, answer, text, *, continued):
        super().__init__([('continue_analysis', {})] if continued else [], lambda row: False,
                         [{'purpose': 'interpretation', 'text': text}])
        self.expected_root_kind = 'explanation'
        self.answer = answer
        self.pages = []
        self.source_views = []
        self.read = False

    def chat(self, messages, system='', tools=None, **kwargs):
        marker = '</accepted_answer_contract>\n'
        if marker in system and not self.read:
            from tests.support.review_observation import read_selected_answer
            view = json.loads(system.split(marker, 1)[1])
            self.source_views.append(view)
            slots = [slot for slot, aid in view['answer_slots'].items() if aid == self.answer['answer_id']]
            assert len(slots) == 1, view['answer_slots']
            response, public = read_selected_answer(self, messages, view, slots[0], tools,
                                                    page_batch=48, source_view=True)
            self.pages = sorted((p for pages in self.read_original_pages.values() for p in pages.values()),
                                key=lambda p: p['offset'])
            if response:
                return response
            assert public['body'] == self.answer['body'] and public['content_sha256'] == self.answer['content_sha256']
            self.read = True
        return super().chat(messages, system=system, tools=tools, **kwargs)


def _check_context_view(follow, old):
    assert not follow.errors and follow.read and follow.pages and follow.pages[-1]['next_offset'] is None
    views = follow.source_views + follow.views
    assert all(not view.get('model_view_issue') and not view['product_slots'] for view in views)
    last = follow.views[-1]
    source, = last['read_answer_sources']
    assert source['answer_id'] == old['answer_id']
    published = {row['ref'] for row in old['render_trace'] if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
    assert len(published) == 6 and {row[0] for row in last['claims']} == published
    assert {r['claim_id'] for r in last['answer_references'].values() if r.get('claim_id')} == published


@pytest.mark.parametrize('history_part',['s18p0','s19p0'])
@pytest.mark.parametrize('readback',[False,True])
def test_explicit_context_question_reads_exact_original_and_requires_real_analysis(engine,tmp_path,history_part,readback):
    """The original source arithmetic distinguishes the real explanation from a delivery certificate."""
    from data_agent.llm.client import Response
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_request_delivery import RemainingReview
    from tests.test_shared_contract_normal_chains import _app, _answer, _cold_refresh_export, _events
    _, cfg = engine
    member = 'tmp/n2-real-1110-r3a/sessions/992d3925939e/analyses/answer_da9799b2ec019aca65c37e28.json'
    with ZipFile('artifacts/n2-natural-20261110-r3/natural-run.zip') as archive:
        original = json.loads(archive.read(member))
    prose={t['part_id']:t['rendered_text'] for t in original['render_trace'] if t['kind']=='text'}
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
    first, review = _six_source_author(charts=False), Review()
    sdk = []
    app, manager = _app(fixed_client(first, sdk), fixed_client(review, sdk))
    sid = 'six_sources_history'
    prompt = '分别完整列出六来源两日金额、变化和记录数，本轮只要事实表。'
    sources = '\n'.join(f'分析文件: M03-source-{i}.csv' for i in range(1, 7))
    attributed = '请分别比较当前六个来源在 2026-09-01 与 2026-09-02 的金额变化。'
    with app.test_client() as http:
        loop, ref, old = _first_six_source_answer(http, manager, first, sid, attributed + prompt + '\n' + sources)
        original_path = cfg.sessions_resolved / sid / ref['path']
        before = original_path.read_bytes()
        if readback:
            review.authorization_permissions = ('continue_analysis',)
            loop.client = fixed_client(ReceiptAuthor([('continue_analysis', {})], lambda p: False), sdk)
            ev = _events(http.post('/api/chat', json={'session_id': sid, 'message': '好的，继续。'}))
            _, _, inherited = _answer(http, manager, sid, ev)
            assert all(o['status']=='answered' for o in inherited['requirement_outcomes'])
            assert sum(r['tool_name'] == 'continue_analysis' for r in loop.context.analysis_state.tool_receipts) == 1
            assert len(review.wire) == 2
            old_delivery, = review.wire[-1]['historical_delivery']
            assert old_delivery['answer_id'] == ref['answer_id'] and len(old_delivery['products']) == 6
        receipts = deepcopy(loop.context.analysis_state.tool_receipts)
        follow = _ContextAuthor(old, prose[history_part], continued=True)
        review.follow = True
        review.authorization_permissions = ('tool_search', 'read_file', 'continue_analysis')
        loop.client = fixed_client(follow, sdk)
        question = '基于刚才六来源结果，解释为什么相对变化一致而绝对变化不同，不要只回原答链接，也不要重复计算。'
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': question}))
        _, message, answer = _answer(http, manager, sid, events)
    _check_context_view(follow, old)
    new_receipts=loop.context.analysis_state.tool_receipts[len(receipts):]
    assert new_receipts and all(r['tool_name'] == 'read_file' for r in new_receipts)
    assert follow.calls.count('continue_analysis') == 1
    refusal, = [m for m in loop.messages if m.get('role') == 'tool' and m.get('name') == 'continue_analysis'
                and m.get('tool_issue', {}).get('code') == 'execution_not_authorized']
    assert 'execution_not_authorized' in refusal['content']
    assert len(review.wire) == 2 + int(readback)
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])==(history_part=='s18p0')
    assert (prose[history_part] in answer['body'])==(history_part=='s18p0')
    assert original_path.read_bytes() == before
    _cold_refresh_export(cfg, sid, message, answer)
    (tmp_path/'context-real-prose.json').write_text(json.dumps({'historical_part':history_part,
        'first':old,'follow':answer,'pages':follow.pages,'review':review.wire,'new_receipts':new_receipts},ensure_ascii=False),encoding='utf8')


def test_actual_browser_third_turn_frame_keeps_old_evidence_out_of_new_delivery_slots(engine,monkeypatch,tmp_path):
    """Run the archived third question through a new complete six-source conversation."""
    from plotly.graph_objects import Figure
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_request_delivery import RemainingReview
    from tests.test_shared_contract_normal_chains import _app, _answer, _events

    def html_only(*args, **kwargs):
        raise OSError('Optional PNG writer unavailable in this witness.')
    monkeypatch.setattr(Figure, 'to_image', html_only)
    case=json.loads(Path('artifacts/n2-publication-simplification-20261110-r5/browser03-capacity-counterexample.json').read_bytes())
    frame = Path(case['actual_source_frame'])
    raw = frame.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==case['frame_sha256']
    captured = json.loads(raw)['request']
    question = '基于第一份六来源结果，解释为什么相对变化一致而绝对变化不同，不要只回原答链接，也不要重复计算。'
    assert any(m.get('role') == 'user' and m.get('content') == question for m in captured['messages'])
    assert case['product_slot_count'] == 72 and case['model_view_issue']['code'] == 'publication_context_size'
    _, cfg = engine
    original_prompts = json.loads(MATRIX.read_bytes())['scenario_inputs']['M03']['prompts']
    first, review = _six_source_author(charts=True, prompt=original_prompts[0]), RemainingReview()
    sdk = []
    app, manager = _app(fixed_client(first, sdk), fixed_client(review, sdk))
    sid = 'six_sources_actual_third'
    with app.test_client() as http:
        loop, ref, old = _first_six_source_answer(http, manager, first, sid, original_prompts[0])
        assert len(old['artifact_refs']) == 6
        aa = cfg.sessions_resolved / sid / ref['path']
        before = aa.read_bytes()
        review.authorization_permissions = ('continue_analysis',)
        loop.client = fixed_client(ReceiptAuthor([('continue_analysis', {})], lambda row: False), sdk)
        ev = _events(http.post('/api/chat', json={'session_id': sid, 'message': original_prompts[1]}))
        _, _, inherited = _answer(http, manager, sid, ev)
        assert all(row['status'] == 'answered' for row in inherited['requirement_outcomes'])

        receipts = deepcopy(loop.context.analysis_state.tool_receipts)
        reason = '相对增幅相同，绝对增量等于各自基数乘以该增幅，因此基数越高绝对增量越大。'
        follow = _ContextAuthor(old, reason, continued=False)
        loop.client = fixed_client(follow, sdk)
        review.authorization_permissions = ('tool_search', 'read_file')
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': question}))
        _, _, answer = _answer(http, manager, sid, events)
    _check_context_view(follow, old)
    assert reason in answer['body'] and all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    new_receipts = loop.context.analysis_state.tool_receipts[len(receipts):]
    assert any(row['tool_name'] == 'read_file' for row in new_receipts)
    assert all(row['tool_name'] in {'tool_search', 'read_file'} for row in new_receipts)
    assert aa.read_bytes() == before and frame.read_bytes() == raw
    (tmp_path/'actual-browser-frame-after.json').write_text(
        json.dumps({'view': follow.views[-1], 'answer': answer, 'events': events}, ensure_ascii=False), encoding='utf8')
