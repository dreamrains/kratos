"""Current A consumers; original inputs and business oracles stay independent."""
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
import csv
from copy import deepcopy
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import zipfile
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_n2_request_delivery import DirectMain
from tests.support.publication_runtime import published_refs


class CurrentWindowAuthor(DirectMain):
    """Fixed semantic proposal, never a host/default/keyword authority."""
    def chat(self,messages,system='',**kwargs):
        from tests.support.publication_runtime import public_product_slots
        response=super().chat(messages,system=system,**kwargs)
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1]) if '</accepted_answer_contract>\n' in system else {}
        for call in response.tool_calls:
            if call.name=='submit_answer':
                filters=([{'kind':'claim','tool':'compare_periods','metric':'amount','quantity':'difference'}]
                    if self.original_complete else [{'kind':'claim','tool':'compare_periods','quantity':q}
                        for q in ('sum','difference','relative_change')]+[
                            {'kind':'claim','tool':'compare_periods','product_kind':'table'}])
                call.arguments['products']=public_product_slots(view,filters)
                self.selected_slots=deepcopy(call.arguments['products'])
        return response

    def review_live(self,view):
        self.validate_review_input(view)
        from data_agent.llm.client import Response
        self.audit_requests.append(deepcopy(view))
        roots=[slot for slot,p in view['parts'].items() if p['kind']=='request']
        assert len(roots)==1 and view['parts'][roots[0]]['text']==self.expected_original_request
        assert 'duties' not in view
        rows={slot:{'disposition':'accept','reason':'Fixed actual presentation; no natural sign-off.'} for slot in view['parts']}
        rows[roots[0]]['disposition']='accept' if self.original_complete else 'gap'
        return Response(text=json.dumps({'command':'submit_review','decisions':rows},ensure_ascii=False))


@pytest.mark.parametrize('delivery', ['inline', 'direct', 'review_timeout'])
def test_current_m01_inline_direct_and_timeout_preserve_original_obligations(engine, delivery, monkeypatch):
    from data_agent.llm.client import HardRequestTimeout, Response, ToolCall
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app, _events, _answer, _cold_refresh_export
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.publication.review_contract import PROTOCOL
    from data_agent.agent.publication.contracts import encode
    evidence = Path('artifacts/g3-completion-20261030-r1/real-s5-full-browser-r5')
    manifest = json.loads((evidence/'r5-stopped-originals.manifest.json').read_text('utf-8'))['files']
    with zipfile.ZipFile(evidence/'r5-stopped-originals.zip') as z:
        csv_name = next(n for n in z.namelist() if n.startswith('run/fixtures/') and n.endswith('/M01-sales.csv'))
        raw = z.read(csv_name)
        assert 'sha256:'+hashlib.sha256(raw).hexdigest() == manifest[csv_name]['sha256']
        request_raw=z.read('run/provider-requests/0012-request.json')
        assert 'sha256:'+hashlib.sha256(request_raw).hexdigest()==manifest['run/provider-requests/0012-request.json']['sha256']
        request = json.loads(request_raw)
        view = json.loads(request['messages'][-1]['content'])
        original, = dict.fromkeys(r['source_request'] for r in view['requirements'] if r.get('source_request'))
    assert len(raw.decode().splitlines()) == 13
    records=list(csv.DictReader(io.StringIO(raw.decode())))
    assert len(records)==12 and sum(Decimal(r['amount']) for r in records)==120

    class Main(_NativeProductModel):
        proposals = []
        failures = []
        def chat(self, messages, system='', tools=None, **kwargs):
            try:
                return self.propose(messages, system=system, tools=tools, **kwargs)
            except Exception as exc:
                self.failures.append(exc)
                raise

        def propose(self, messages, system='', tools=None, **kwargs):
            current = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            offered, = current['current_uploads']['uploads']
            assert offered['filename'] == 'M01-sales.csv' and offered['sha256'] == self.ticket['sha256']
            describe = next(t for t in tools if t['name'] == 'describe_dataset')
            start = next(t for t in tools if t['name'] == 'start_analysis')
            if not self.loaded:
                self.dataset = offered['dataset']
                for _, arguments in self.actions:
                    arguments['name'] = self.dataset
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            self.proposed_calls=getattr(self,'proposed_calls',[])+[(call.name,deepcopy(call.arguments)) for call in response.tool_calls]
            if not response.tool_calls or response.tool_calls[0].name != 'submit_answer':
                return response
            refs = _current_answer_references(current)
            version, = {r['text'] for r in refs.values()
                        if r['kind'] == 'identifier' and r.get('text','').startswith('dv_')}
            def scalar(value, statistic, metric=None):
                products={row['ref'] for row in current['product_slots'].values()
                    if row['kind']=='claim' and row.get('target',{}).get('dataset')==self.dataset
                    and row['target'].get('tool')=='describe_dataset'
                    and row['target'].get('statistic')==statistic
                    and (metric is None or row['target'].get('metric')==metric)}
                candidates = [key for key,row in refs.items()
                    if row['kind']=='quantity' and row['path']==[] and row['value']==value
                    and row['claim_id'] in products]
                assert len(candidates)==1, (value,candidates)
                return candidates[0]
            args = {'content':[{'purpose':'interpretation','runs':[
                {'text':'当前上传销售订单共有'}, {'ref':scalar(12,'rows'),'display':'raw'},
                {'text':'条记录，amount合计'}, {'ref':scalar(120,'sum','amount'),'display':'raw'},
                {'text':f'。来源为M01-sales.csv，来源版本 {version}，起于 2026-09-01；amount单位未声明。这里只是当前文件的描述统计，不证明活动因果效果或未来趋势。'}]},
                {'purpose':'conditional_action','text':'建议先确认amount单位及订单标识，再按相同口径收集后续数据；若口径改变或结果无法复核，停止比较并先排查来源。'}]}
            if delivery != 'inline':
                args['content'][0] = {'purpose':'interpretation','text':
                    '当前文件为描述统计范围，单位未声明，不证明活动因果效果或未来趋势。'}
                args['products']=[slot for slot,row in current['product_slots'].items() if row['kind']=='claim'
                    and row.get('target',{}).get('dataset')==self.dataset
                    and row['target'].get('statistic') in {'rows','sum'}]
            self.proposals.append(deepcopy(args))
            return Response(tool_calls=[ToolCall('inline_terminal','submit_answer',args)])

    class Reviewer(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                return super().chat(messages,system=system,tools=tools,**kwargs)
            assert system == INSTRUCTIONS and not tools
            q = json.loads(messages[-1]['content'])
            assert q['protocol'] == PROTOCOL and 'requests' not in q
            self.validate_review_input(q)
            self.audit_requests.append(q)
            # A reviews the whole original, including available context; a
            # preview must never become a presented result or completion proof.
            previews={c['id'] for c in q['claims'] if c['label']=='源表当前顺序前行预览'}
            assert not any(product.get('source') in previews for product in q['products'].values())
            if delivery == 'inline':
                assert all(not part.get('quantities') for part in q['parts'].values())
            if delivery == 'review_timeout':
                raise HardRequestTimeout('Controlled original M01 review deadline')
            decisions = {s: ({'disposition':'accept', 'relation':'unresolved', 'limitations':[],
                              'reason':'固定作者交付验证'} if p['kind'] == 'hypothesis' else
                             {'disposition':'accept', 'reason':'固定作者交付验证'})
                         for s, p in q['parts'].items()}
            roots = [p for p in q['parts'].values() if p['kind']=='request']
            assert len(roots)==1 and roots[0]['text']==original
            assert roots[0]['membership_sha256']
            assert 'duties' not in q
            claims_by_slot={c['id']:c for c in q['claims']}
            if delivery == 'inline':
                bound, = [p for p in q['parts'].values() if p.get('retained_bindings')]
                assert set(bound['retained_bindings'].values()) == {'12','120'}
                # The full request also receives other real context claims.
                # Exact value-to-original proof is checked on the host trace below.
            else:
                assert {claims_by_slot[p['source']]['value'] for p in q['products'].values()} == {12,120}
                assert set(roots[0]['products']) == set(q['products'])
            return Response(text=encode({'command':'submit_review', 'decisions':decisions}))

    # A: one review sees the full original and retained composition.
    # The host independently proves each actual product and render span.
    reviewer = Reviewer('',None,None,{},[],expected_root_kind='result',expected_result_available=True,review_original=original)
    reviewer.review_texts.update({
        '当前文件为描述统计范围，单位未声明，不证明活动因果效果或未来趋势。',
        '建议先确认amount单位及订单标识，再按相同口径收集后续数据；若口径改变或结果无法复核，停止比较并先排查来源。'})
    main = Main('', 'orders', 'describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':['amount']}, [], expected_result_available=True,
        batch_actions=True)
    if delivery == 'direct':
        main.actions.append(('preview_data', {'name':'orders','n':12}))
    _,cfg = engine
    app, manager = _app(main, reviewer)
    sid='n2_original_m01_inline'
    from data_agent.agent.loop import AgentLoop
    stream = AgentLoop.stream_turn
    observed_errors = []
    def observe(loop, *args, **kwargs):
        try:
            for event in stream(loop, *args, **kwargs):
                identities=loop.context.workspace._publication_source_identities()
                if main.dataset in identities:
                    identity=identities[main.dataset]
                    assert {origin['file_sha256'] for origin in identity['source_origins']}=={main.ticket['sha256']}
                    version=identity['version_id']
                    reviewer.review_texts.add(f'当前上传销售订单共有12条记录，amount合计120。来源为M01-sales.csv，来源版本 {version}，起于 2026-09-01；amount单位未声明。这里只是当前文件的描述统计，不证明活动因果效果或未来趋势。')
                if event['type'] == 'error':
                    observed_errors.append(event)
                yield event
        except Exception as exc:
            observed_errors.append(exc)
            raise
    monkeypatch.setattr(AgentLoop, 'stream_turn', observe)
    with app.test_client() as http:
        uploaded=http.post('/api/upload',data={'file':(io.BytesIO(raw),'M01-sales.csv')},content_type='multipart/form-data')
        assert uploaded.status_code==200
        main.ticket=uploaded.get_json()
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':original,'uploads':[main.ticket]}))
        assert not main.failures, main.failures
        assert not observed_errors, observed_errors
        loop,saved,answer=_answer(http,manager,sid,events,
            audit_status='unavailable' if delivery == 'review_timeout' else 'reviewed')
    assert len(main.proposals)==1
    assert ('products' not in main.proposals[0] if delivery=='inline' else len(main.proposals[0]['products'])==2)
    timed_out = delivery == 'review_timeout'
    assert answer['audit_status'] == ('unavailable' if timed_out else 'reviewed')
    assert all(r['status'] == ('partial' if timed_out else 'answered') for r in answer['requirement_outcomes'])
    claims={c['id']:c for c in answer['source_snapshot']['claims']}
    published = [t for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'
                 and (claims[t['ref']]['target'].get('statistic') == 'rows' or
                      claims[t['ref']]['target'].get('statistic') == 'sum')]
    assert len(published) == 2
    assert {claims[t['ref']]['value'] for t in published} == {12,120}
    request_trace, = [t for t in answer['render_trace'] if t['kind'] == 'request']
    # A: the one review owns the complete original; host bindings above
    # independently prove each actual value. No keyword-derived result duty.
    assert request_trace['semantic_reviewed'] is (not timed_out)
    assert request_trace['disposition'] == ('unassessed' if timed_out else 'accepted')
    for trace in published:
        assert [t for t in answer['render_trace'] if t.get('ref')==trace['ref']
            and t['kind']=='claim' and t['disposition']=='accepted']==[trace]
        assert answer['body'][trace['start']:trace['end']]==trace['rendered_text']
        if delivery == 'inline':
            assert trace['inline'] and trace['host_binding']['proof']
    assert 'M01-sales' in answer['body'] and '单位未声明' in answer['body']
    receipt,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
    identity=answer['source_snapshot']['data_identities'][main.dataset]
    assert identity==receipt['data_identities'][main.dataset] and identity['version_id']
    assert {o['file_sha256'] for o in identity['source_origins']}=={main.ticket['sha256']}
    if delivery == 'inline':
        assert 'M01-sales.csv' in answer['body'] and '来源版本' in answer['body']
    if timed_out:
        assert '条件性建议未核' in answer['body'] and '停止比较' not in answer['body']
    else:
        assert '未来趋势' in answer['body'] and '停止比较' in answer['body']
    assert len(reviewer.audit_requests)==1 and len(reviewer.authorization_requests)==1
    assert 'record_evidence_record' not in main.calls and 'load_data' not in main.calls
    assert 'ask_user_question' not in main.calls
    assert all(args['datasets']==[main.dataset] for name,args in main.proposed_calls if name=='start_analysis')
    assert all(args['name']==main.dataset for name,args in main.proposed_calls if name=='describe_dataset')
    assert all(not args.get('source_unit_columns') for name,args in main.proposed_calls if name=='describe_dataset')
    if delivery == 'direct':
        assert 'preview_data' in main.calls and '前行预览' not in answer['body']
    result=_cold_refresh_export(cfg,sid,saved,answer)
    assert result['export']['status']=='exported'


@pytest.mark.parametrize('limited', [False, True])
def test_current_m01_windows_and_explicit_difference_share_live_and_saved_selection(engine, limited):
    import pandas as pd
    from pathlib import Path
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.renderer import claim_text
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    loop, _ = engine
    data = pd.read_csv('tests/fixtures/s5rf02-m01/M01-action.csv', parse_dates=['date'])
    loop.context.workspace.add('M01-action', data)
    from data_agent.tools.data_io import _record_trust_workflow
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state, dataset='M01-action',
        df=data, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    prompt = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))[
        'scenario_inputs']['M01']['prompts'][3]
    if limited:
        prompt = '比较M01-action两个原窗口的amount，只报告差值，不展示其他统计。'
    main = CurrentWindowAuthor('compare_periods', {'name':'M01-action','date_col':'date',
        'metrics':'amount' if limited else 'amount,campaign_cost,net_contribution,orders',
        'period_a':'2026-09-07~2026-09-13','period_b':'2026-09-14~2026-09-20'}, dataset='M01-action')
    main.expected_original_request = prompt  # Independent input, not the author-read request cache.
    main.original_complete = limited  # Full original AND advice is deliberately absent.
    loop.client = loop.auxiliary_llm_client = main
    from tests.support.review_observation import observed_events
    events=observed_events(loop,'stream_turn',prompt)
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    claims = answer['source_snapshot']['claims']
    selected = set(published_refs(answer, 'claim'))
    quantities = {r['id']:r['quantity'] for r in catalogue(claims)}
    assert selected
    assert len(main.audit_requests)==1
    if limited:
        assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
    assert {main.offered[slot]['ref'] for slot in main.selected_slots} == selected
    live = ''.join(e['text'] for e in events if e['type']=='text_delta')
    assert live==answer['body']
    workbench = '\n'.join(g['rendered_content'] for g in main.live)
    for claim in claims:
        rendered = claim_text(claim, context=claims).split('\n\n', 1)[0]
        if claim['id'] in selected:
            traces = [t for t in answer['render_trace'] if t['kind'] == 'claim' and t['ref'] == claim['id']
                      and t['disposition'] == 'accepted']
            assert len(traces) == 1 and traces[0]['rendered_text']
            assert answer['body'][traces[0]['start']:traces[0]['end']] == traces[0]['rendered_text']
            if not isinstance(claim['value'], (dict, list)):
                assert str(claim['value']) in live
        if limited and quantities[claim['id']] != 'difference' and not isinstance(claim['value'], (dict, list)):
            assert rendered not in live and rendered not in answer['body']
            assert str(claim['value']) in workbench
    if limited:
        assert len(selected) == 1 and {quantities[c] for c in selected} == {'difference'}
        assert next(c['value'] for c in claims if c['id'] in selected) == 70
    else:
        values = [c['value'] for c in claims if c['id'] in selected]
        assert all(value in values for value in [700,770,140,175,560,595,70,77])
        assert '2026-09-07' in live and '2026-09-20' in live
        for metric, a, b in [('amount',700,770),('campaign_cost',140,175),
                             ('net_contribution',560,595),('orders',70,77)]:
            escaped = metric.replace('_', '\\_')
            section = answer['body'].split(escaped + '（求和）', 1)[1].split('来源与口径', 1)[0]
            assert f'| {a}.0 | {b}.0 | {float(b-a)} |' in section
        # No authored advice is supplied: products cannot prove the user's AND rule.
        assert all(r['status'] != 'answered' for r in answer['requirement_outcomes'])
    saved = load_session(loop.session_id)
    message = next(m for m in saved['messages'] if m.get('answer_id') == answer['answer_id'])
    assert message['content'] == answer['body']
    exported = export_assistant_reply(loop.session_id, format='markdown', reply_id=message['reply_id'],
                                      title='Original window products', include_charts=False)
    assert not exported.get('error'), exported
