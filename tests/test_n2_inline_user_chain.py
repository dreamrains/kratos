"""Original M01 input through normal HTTP and inline scalar publication.

The independent fixed reviewer is a host-contract witness, never a natural
semantic verdict. Original request/data are read from SHA-sealed R5 evidence.
"""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import zipfile
import csv
from decimal import Decimal
import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('delivery', ['inline', 'direct', 'review_timeout'])
def test_original_m01_inline_scalars_publish_once_and_survive_cold_export(engine, delivery, monkeypatch):
    from data_agent.llm.client import HardRequestTimeout, Response, ToolCall
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_shared_contract_normal_chains import _app, _events, _answer, _cold_refresh_export
    from data_agent.agent.publication.live_review import INSTRUCTIONS, PROTOCOL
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
            assert 'ask_user_question' not in {tool['name'] for tool in tools or []}
            describe = next(t for t in tools if t['name'] == 'describe_dataset')
            start = next(t for t in tools if t['name'] == 'start_analysis')
            assert start['parameters']['properties']['datasets']['items']['enum'] == [offered['dataset']]
            assert not any(line.startswith('- ' + offered['dataset'] + '__raw:') for line in system.splitlines())
            unit_schema = describe['parameters']['properties']['source_unit_columns']['additionalProperties']
            assert 'amount' not in unit_schema['enum'] and 'channel' in unit_schema['enum']
            if not self.loaded:
                self.dataset = offered['dataset']
                for _, arguments in self.actions:
                    arguments['name'] = self.dataset
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            if not response.tool_calls or response.tool_calls[0].name != 'submit_answer':
                return response
            refs = current['answer_references']
            version, = {r['text'] for r in refs.values()
                        if r['kind'] == 'identifier' and r.get('text','').startswith('dv_')}
            def scalar(value, statistic, metric=None):
                products={row['ref'] for row in current['product_slots'].values()
                    if row['kind']=='claim' and row.get('target',{}).get('dataset')==self.dataset
                    and row['target'].get('tool')=='describe_dataset'
                    and row['target'].get('statistic')==statistic
                    and row['included_by_default']
                    and (metric is None or row['target'].get('metric')==metric)}
                candidates = [key for key,row in refs.items()
                    if row['kind']=='quantity' and row['path']==[] and row['value']==value
                    and row['claim_id'] in products]
                assert len(candidates)==1, (value,candidates)
                return candidates[0]
            args = {'content':[{'purpose':'interpretation','runs':[
                {'text':'当前上传销售订单共有'}, {'ref':scalar(12,'rows'),'display':'raw'},
                {'text':'条记录，amount合计'}, {'ref':scalar(120,'sum','amount'),'display':'raw'},
                {'text':f'。来源为M01-sales.csv，版本 {version}，起于 2026-09-01；amount单位未声明。这里只是当前文件的描述统计，不证明活动因果效果或未来趋势。'}]},
                {'purpose':'conditional_action','text':'建议先确认amount单位及订单标识，再按相同口径收集后续数据；若口径改变或结果无法复核，停止比较并先排查来源。'}]}
            if delivery != 'inline':
                args['content'][0] = {'purpose':'interpretation','text':
                    '当前文件为描述统计范围，单位未声明，不证明活动因果效果或未来趋势。'}
            self.proposals.append(deepcopy(args))
            return Response(tool_calls=[ToolCall('inline_terminal','submit_answer',args)])

    class Reviewer(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            assert system == INSTRUCTIONS and not tools
            q = json.loads(messages[-1]['content'])
            assert q['protocol'] == PROTOCOL and 'requests' not in q
            self.audit_requests.append(q)
            from tests.support.gate_evidence import gate1_numbers
            count, _, _ = gate1_numbers(q)
            assert count <= 20, 'M01-original-dispatch claims over bound'
            rows = [c for c in q['claims'] if c.get('target', {}).get('statistic') == 'rows']
            sums = [c for c in q['claims'] if c.get('target', {}).get('statistic') == 'sum'
                    and c['target'].get('metric') == 'amount']
            assert len(rows) == len(sums) == 1
            assert rows[0]['value'] == 12 and sums[0]['value'] == 120
            assert not any(c.get('target', {}).get('tool') == 'preview_data' for c in q['claims'])
            if delivery == 'inline':
                assert all(not part.get('quantities') for part in q['parts'].values())
            if delivery == 'review_timeout':
                raise HardRequestTimeout('Controlled original M01 review deadline')
            slot, coverage = next(iter(q['coverage'].items()))
            refs = q['reference_slots']
            products = {s: True for s, ref in refs.items() if ref in {rows[0]['id'], sums[0]['id']}}
            assert len(products) == 2 and coverage['root']
            decisions = {s: ({'disposition':'accept', 'relation':'unresolved', 'limitations':[],
                              'reason':'固定作者交付验证'} if p['kind'] == 'hypothesis' else
                             {'disposition':'accept', 'reason':'固定作者交付验证'})
                         for s, p in q['parts'].items()}
            residual = ''.join(o['text'] for o in coverage['obligations'])
            assert '有条件的行动建议' in residual and '停止条件' in residual
            assert '关键业务事实' not in residual and '分析文件:' not in residual
            outcomes = {o['id']: {'kind': o.get('kind') or 'explanation', 'outcome': 'satisfied'}
                        for o in coverage['obligations']}
            return Response(text=encode({'command':'submit_review', 'decisions':decisions,
                                         'coverage':{slot:{'outcomes':outcomes}}}))

    # The reviewer checks only the unresolved language. Actual result
    # support and its final render trace belong to the host.
    reviewer = Reviewer('',None,None,{},[],expected_root_kind='result',expected_result_available=True)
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
    assert len(main.proposals)==1 and 'products' not in main.proposals[0]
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
    result_check, = [check for check in request_trace['host_obligation_checks'] if check['kind'] == 'result']
    assert set(result_check['support_refs']) == {t['ref'] for t in published}
    for trace in published:
        assert [t for t in answer['render_trace'] if t.get('ref')==trace['ref']
            and t['kind']=='claim' and t['disposition']=='accepted']==[trace]
        assert answer['body'][trace['start']:trace['end']]==trace['rendered_text']
        if delivery == 'inline':
            assert trace['inline'] and trace['host_binding']['proof']
    assert 'M01-sales' in answer['body'] and '单位未声明' in answer['body'] and '来源版本' in answer['body']
    if delivery == 'inline':
        assert 'M01-sales.csv' in answer['body']
    if timed_out:
        assert '条件性建议未核' in answer['body'] and '停止比较' not in answer['body']
    else:
        assert '未来趋势' in answer['body'] and '停止比较' in answer['body']
    assert len(reviewer.audit_requests)==1 and not reviewer.authorization_requests
    assert 'record_evidence_record' not in main.calls and 'load_data' not in main.calls
    if delivery == 'direct':
        assert 'preview_data' in main.calls and '前行预览' not in answer['body']
    result=_cold_refresh_export(cfg,sid,saved,answer)
    assert result['export']['status']=='exported'
