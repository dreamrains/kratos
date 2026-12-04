from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import native_method_result
from tests.support.publication_inputs import persist_original_data,load_original_input
from data_agent.tools.registry import registry
from tests.support.publication_inputs import observed_dispatch_original,verified_dispatch_original
from data_agent.agent import operation_effects
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
"""Chart source bindings, original count receipts, and literal captions."""
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import hashlib
import json
import os
from copy import deepcopy
from functools import partial
from pathlib import Path

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA, encode

from tests.support.chart_publication import (
    _chart_aggregation_args,
    _chart_aggregation_frame,
    _chart_aggregation_values,
    save_chart_probe,
)
from tests.support.publication_runtime import _NativeProductModel
from tests.support.source_units import unit_request as request
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_shared_contract_normal_chains import engine as detached_engine


E = Path(os.environ.get('DATA_AGENT_S3_CHART_BINDING_EVIDENCE', 'tmp/s3-chart-binding-20261014-r2/evidence'))


E.mkdir(exist_ok=True)


_save_chart_binding_probe = partial(save_chart_probe, E)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['funnel_json','line_json','result_data','result_missing','result_json','result_only','result_same','json_only_funnel','json_only_line','dataset_only_funnel','result_tamper','result_ambiguous'])
def test_chart_selectors_source_binding_s3_chart_binding(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,cfg=engine;w=loop.context.workspace;persist_original_data(loop,'orders',pd.DataFrame({'x':[1,2,3,4,5],'y':[100,50,30,20,10],'step':['A','B','C','D','E'],'count':[100,50,30,20,10]}));persist_original_data(loop,'alternative',pd.DataFrame({'x':[1,2,3,4],'actual':[999,998,997,996]}));loop._reset_turn_tracking()
 p={'chart_type':'line','x_col':'x','y_col':'y','data':'orders','data_json':'[{"x":1,"y":999},{"x":2,"y":888}]'}
 before=w._publication_source_identities();saved=[]
 if case in {'funnel_json','json_only_funnel','dataset_only_funnel'}:p={'chart_type':'funnel','data':'orders','data_json':'[{"step":"A","count":999},{"step":"B","count":1}]'}
 if case=='json_only_funnel':p.pop('data')
 if case=='dataset_only_funnel':p.pop('data_json')
 if case=='json_only_line':p.pop('data')
 if case.startswith('result_'):
  rid,_=execute(loop,'curve_fitting',{'name':'orders','x_col':'x','y_col':'y','zero_values':'keep'});ref=next(z for z in loop.context.analysis_state.tool_receipts if z['id']==rid)['detail_ref']['path'];p={'chart_type':'line','x_col':'x','y_col':'actual','result_ref':ref}
  if case=='result_data':p['data']='alternative'
  if case=='result_missing':p['data']='not_loaded'
  if case=='result_json':p['data_json']='[{"x":1,"actual":999},{"x":2,"actual":888}]'
  if case=='result_same':p['data']='orders'
  if case=='result_tamper':(cfg.sessions_resolved/loop.session_id/ref).write_bytes(b'{"chart_data":[]}')
  if case=='result_ambiguous':loop.context.analysis_state.tool_receipts[-1]['data_identities']['alternative']=w._publication_data_identity('alternative')
 def stop(fig,title,metadata):saved.append({'metadata':deepcopy(metadata),'figure':json.loads(fig.to_json())});raise RuntimeError('stop before file write')
 monkeypatch.setattr(v,'_save_chart',stop);result=native_method_result(loop,'create_chart',p,route=route).summary
 after=w._publication_source_identities();_save_chart_binding_probe(case+'_'+route+'.json',{'input':p,'saved':saved,'result':result,'before':before,'after':after,'actual_chart_writes':0,'provider_calls':0});assert before==after
 if case in {'funnel_json','line_json','result_data','result_missing','result_json','result_tamper','result_ambiguous'}:
  assert not saved,'Conflicting or unverified chart source reached save'
  err=json.loads(result)
  if case in {'funnel_json','line_json','result_json'}:
   assert err['error_type']==err['code']=='chart_source_conflict'
   assert err['fault_scope']=='call' and err['recoverability']=='correct_proposal'
   assert err['path']==['data_json']
  else:assert err['code']=='chart_result_source_invalid' and err['phase']=='admission'
 else:
  assert len(saved)==1
  meta=saved[0]['metadata']
  if case.startswith('json_only'):assert meta['dataset']=='' and meta['data_identity']=={} and meta['source_kind']=='inline_json' and meta['purpose']=='exploratory'
  else:assert meta['dataset']=='orders' and meta['data_identity']['version_id']==before['orders']['version_id']
  if case in {'result_same','result_only'}:assert meta['result_binding']['result_ref']==p['result_ref'] and meta['source_kind']=='result_ref'
  if case=='dataset_only_funnel':assert saved[0]['figure']['data'][0]['x']==[100,50,30,20,10]


@pytest.mark.parametrize('case', ['funnel_conflict', 'line_conflict', 'inline_only', 'dataset_funnel', 'result_omitted', 'result_same', 'result_mismatch', 'result_json'])
def test_normal_actual_chart_source_binding_s3_chart_binding(detached_engine, monkeypatch, case):
    import re, io
    import plotly.graph_objects as go
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from html.parser import HTMLParser
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _, cfg = detached_engine

    def no_png(*a, **kw):
        raise RuntimeError('controlled static renderer unavailable; actual HTML retained')
    monkeypatch.setattr(go.Figure, 'to_image', no_png)
    content = '加载上传文件，将其命名为experiment；根据真实注册数据或其已计算回执绘图，JSON只作探索，不得替代上传数据。'
    args = {'chart_type': 'funnel', 'data': 'experiment', 'title': 'Bound source ' + case}
    raw = b'x,y,step,count\n1,100,A,100\n2,50,B,50\n3,30,C,30\n4,20,D,20\n5,10,E,10\n'
    prep = []
    if case in {'funnel_conflict', 'inline_only'}:
        args['data_json'] = '[{"step":"A","count":999},{"step":"B","count":1}]'
    if case == 'inline_only':
        args.pop('data')
    if case == 'dataset_funnel':
        prep = [('funnel_analysis', {'name': 'experiment', 'mode': 'aggregate', 'step_col': 'step', 'count_col': 'count'})]
    if case == 'line_conflict':
        args.update(chart_type='line', x_col='x', y_col='y', data_json='[{"x":1,"y":999},{"x":2,"y":888}]')
    if case.startswith('result_'):
        args.update(chart_type='line', x_col='x', y_col='actual')
        args.pop('data')
        prep = [('curve_fitting', {'name': 'experiment', 'x_col': 'x', 'y_col': 'y', 'zero_values': 'keep'})]
        if case == 'result_same':
            args['data'] = 'experiment'
        if case == 'result_mismatch':
            args['data'] = 'not_loaded'
        if case == 'result_json':
            args['data_json'] = '[{"x":1,"actual":999},{"x":2,"actual":888}]'
    if case in {'funnel_conflict', 'line_conflict'}:
        prep = [('describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []})]
        args.update(purpose='evidence', evidence_ids='$source_count')

    class Model(_NativeProductModel):

        def __init__(self, *args, **kwargs):
            super().__init__(*args, batch_actions=False, **kwargs)

        def chat(self, messages, system='', **kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if case.startswith('result_') and self.actions and (self.actions[0][0] == 'create_chart') and (not self.args.get('result_ref')):
                last = next((m['content'] for m in reversed(messages) if m.get('role') == 'tool' and m.get('name') == 'curve_fitting'))
                match = re.search('\\[detail: (tool_outputs/[^\\] ]+_detail\\.json)\\]', last)
                assert match, last
                self.args['result_ref'] = match.group(1)
            if (case == 'dataset_funnel' or (case.startswith('result_') and case != 'result_mismatch')) and self.actions and (self.actions[0][0] == 'create_chart'):
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                producer = 'funnel_analysis' if case == 'dataset_funnel' else 'curve_fitting'
                candidates = [p for p in model_product_slots(view).values() if p['kind'] == 'claim' and p.get('target', {}).get('tool') == producer and (p['target'].get('dataset') == 'experiment') and (p['target'].get('business_product', {}).get('kind') in {'series', 'table'})]
                if candidates:
                    self.args.update(purpose='evidence', evidence_ids=candidates[0]['ref'])
            response = super().chat(messages, system=system, **kw)
            return response
    model = Model(content, 'experiment', 'create_chart', args, [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}], prep, expected_result_available=case not in {'result_mismatch', 'inline_only'})
    if case.startswith('result_'):
        from data_agent.agent.context import get_current_context
        import data_agent.tools.result_reference as references
        auxiliary = Model(content, 'experiment', 'create_chart', deepcopy(args), [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}], deepcopy(prep), expected_result_available=case not in {'result_mismatch', 'inline_only'})
        result_reads = []
        producer_calls = []
        original_chart_reader = references.load_chart_result_reference
        original_execute = registry.execute

        def observed_chart_reader(reference, *, dataset=''):
            call = {'reference': reference, 'dataset': dataset}
            try:
                value = original_chart_reader(reference, dataset=dataset)
            except Exception as exc:
                call.update(error_type=type(exc).__name__, error=str(exc))
                result_reads.append(call)
                raise
            call.update(payload=deepcopy(value[0]), binding=deepcopy(value[1]), resolved_dataset=value[2])
            result_reads.append(call)
            return value

        def observed_execute(name, params):
            if name not in {'curve_fitting', 'create_chart'}:
                return original_execute(name, params)
            context = get_current_context()
            call = {'tool': name, 'arguments': deepcopy(params), 'predispatch': observed_dispatch_original(context, name, params)}
            value = original_execute(name, params)
            call.update(summary=value.summary, data=deepcopy(value.data))
            producer_calls.append(call)
            return value
        monkeypatch.setattr(references, 'load_chart_result_reference', observed_chart_reader)
        monkeypatch.setattr(registry, 'execute', observed_execute)
        manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: auxiliary)
    else:
        manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'chart_binding_' + case
    with app.test_client() as h:
        ticket = h.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        res = h.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in res.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = h.get('/api/sessions/' + sid).get_json()
    root = cfg.sessions_resolved / sid
    saved = load_session(sid)
    msg = saved['messages'][-1]
    answer = read_answer(sid, msg['answer_ref']) if msg.get('answer_ref') else None
    html = list((root / 'charts').glob('*.html'))
    metadata = [json.loads(p.with_suffix('.json').read_text(encoding='utf-8')) for p in html]
    state = json.loads((root / 'analysis_state.json').read_text(encoding='utf-8'))
    ends = [v for k, v in events if k == 'turn_end']
    _save_chart_binding_probe('normal_' + case + '.json', {'case': case, 'input': args, 'raw_hex': raw.hex(), 'ticket': ticket, 'calls': model.calls, 'events': events, 'refresh': refresh, 'saved': saved, 'answer': answer, 'metadata': metadata, 'html': [str(p) for p in html], 'state': state, 'session_dir': str(root), 'provider_calls': 0, 'visual': 'unassessed', 'static_png': 'controlled first failure'})
    assert len(ends) == 1
    if case in {'dataset_funnel', 'result_omitted', 'result_same'}:
        assert ends[0]['status'] == 'completed' and answer['requirement_outcomes'][0]['status'] == 'answered', events
        assert len(html) == 1 and metadata[0]['dataset'] == 'experiment'
        figure = metadata[0]['figure']
        assert figure['data'][0]['x'] == ([100, 50, 30, 20, 10] if case == 'dataset_funnel' else [1.0, 2.0, 3.0, 4.0, 5.0])
        assert metadata[0]['source_kind'] == ('dataset' if case == 'dataset_funnel' else 'result_ref')
        if case.startswith('result_'):
            assert metadata[0]['result_binding']['result_ref'] == model.args['result_ref']
        if case == 'result_omitted':
            assert 'data' not in model.args
        if case == 'result_same':
            assert model.args['data'] == 'experiment'
        assert answer['body'] == saved['messages'][-1]['content'] == ends[0]['reply_content']
        published, = answer['artifact_refs']
        chart_receipt, = [r for r in state['tool_receipts'] if r['tool_name'] == 'create_chart']
        assert published['target']['dataset'] == 'experiment'
        assert published['target']['data_identities'] == chart_receipt['data_identities']
        identity = chart_receipt['data_identities']['experiment']
        assert identity['version_id'] == metadata[0]['data_identity']['version_id']
        assert any((o.get('file_sha256') == ticket['sha256'] and o.get('session_id') == sid for o in identity['source_origins']))
        caption = '图表数据来源：experiment；数据版本：' + identity['version_id'] + '。'

        class CaptionHTML(HTMLParser):

            def __init__(self):
                super().__init__()
                self.parts = []

            def handle_data(self, text):
                self.parts.append(text)

        def caption_visible(markdown):
            parsed = CaptionHTML()
            parsed.feed(markdown)
            return ''.join(parsed.parts)
        span, = [t for t in answer['render_trace'] if t['kind'] == 'artifact' and t['ref'] == published['id'] and (t['disposition'] == 'accepted')]
        caption_block, separator, _ = span_text(answer, span).partition('\n\n')
        assert separator and caption_visible(caption_block).strip() == caption and '/api/files/' not in span_text(answer, span)
        assert answer['body'][span['start']:span['end']] == span_text(answer, span)
        assert caption_visible(answer['body']).count(caption) == 1 and ''.join((v['text'] for k, v in events if k == 'text_delta')) == answer['body']
        assert any((m.get('content') == answer['body'] and m.get('answer_ref') == msg['answer_ref'] for m in refresh['messages']))
        assert caption in caption_visible(answer['body'])
        selected_public = [{key: published[key] for key in ('id', 'type', 'description', 'sha256')} | {'path': 'sessions/' + sid + '/' + published['path']}]
        assert ends[0]['reply_artifacts'] == selected_public
        placement = {'artifact_id': published['id'], 'start': span['start'], 'end': span['end']}
        assert ends[0]['reply_placements'] == [placement]
        refreshed_owner, = [m for m in refresh['messages'] if m.get('answer_ref') == msg['answer_ref']]
        assert refreshed_owner['accepted_artifacts'] == selected_public and refreshed_owner['content'] == answer['body']
        assert refreshed_owner['reply_placements'] == [placement]
    elif case == 'inline_only':
        assert len(html) == 1 and metadata[0]['data_identity'] == {} and (metadata[0]['source_kind'] == 'inline_json')
        assert answer['requirement_outcomes'][0]['status'] != 'answered' and (not answer['artifact_refs'])
        assert next((t for t in state['tool_receipts'] if t['tool_name'] == 'create_chart'))['data_identities'] == {}
    elif case == 'result_mismatch':
        assert ends[0]['status'] == 'completed' and answer['requirement_outcomes'][0]['status'] != 'answered' and (not html) and (not any((t['tool_name'] == 'create_chart' for t in state['tool_receipts'])))
    else:
        assert case in {'funnel_conflict', 'line_conflict', 'result_json'}
        assert ends[0]['status'] == 'completed' and answer['requirement_outcomes'][0]['status'] != 'answered'
        assert not html and not answer['artifact_refs']
        issue, = [row for event, row in events if event == 'tool_issue' and row['name'] == 'create_chart']
        assert issue['code'] == 'chart_source_conflict'
        assert not any(row['tool_name'] == 'create_chart' for row in state['tool_receipts'])
    if case.startswith('result_'):
        actual_loop = manager.get(sid)
        assert model is not auxiliary and actual_loop.client is model and (actual_loop.auxiliary_llm_client is auxiliary)
        from data_agent.agent.publication.facts import load_receipt_result
        from data_agent.agent.tool_execution import load_execution_binding
        from data_agent.session.history import list_artifacts
        curve_receipt, = [r for r in actual_loop.context.analysis_state.tool_receipts if r['tool_name'] == 'curve_fitting']
        with use_agent_context(actual_loop.context):
            _, loaded, curve, binding = load_receipt_result(session_id=sid, receipt_id=curve_receipt['id'])
            curve_dispatch, curve_proof = verified_dispatch_original(actual_loop, curve_receipt)
            registered = list_artifacts(sid)
        assert loaded == curve_receipt and curve_receipt['arguments'] == prep[0][1]
        detail = root / curve_receipt['detail_ref']['path']
        detail_raw = detail.read_bytes()
        assert json.loads(detail_raw) == curve and 'sha256:' + hashlib.sha256(detail_raw).hexdigest() == curve_receipt['detail_ref']['sha256']
        assert model.args['result_ref'] == curve_receipt['detail_ref']['path']
        assert curve_dispatch['method'] == 'curve_fitting' and curve_dispatch['method_parameters'] == registry.get(curve_dispatch['method']).effective_arguments(curve_receipt['arguments'])
        before_curve, = [c['predispatch'] for c in producer_calls if c['tool'] == 'curve_fitting']
        assert before_curve['binding'] == curve_dispatch and before_curve['sha256'] == curve_receipt['execution_binding_ref']['sha256']
        assert curve['parameters']['zero_values'] == curve_receipt['arguments']['zero_values'] == 'keep'
        assert curve['zero_value_semantics'] == 'unknown' and curve['claim_ceiling'] == 'descriptive'
        assert curve['effective_n'] == 5 and [p['x'] for p in curve['points']] == [1.0, 2.0, 3.0, 4.0, 5.0]
        assert [p['y'] for p in curve['points']] == [100.0, 50.0, 30.0, 20.0, 10.0]
        assert len(curve['chart_data']) == 5 and {f['family'] for f in curve['fits']} == {'power', 'exponential', 'logarithmic'}
        for index, row in enumerate(curve['chart_data']):
            assert row['x'] == curve['points'][index]['x'] and row['actual'] == curve['points'][index]['y']
            assert all((row[fit['family'] + '_fit'] == fit['predicted'][index] for fit in curve['fits']))
        assert binding['data_identities'] == curve_receipt['data_identities']
        identity = curve_receipt['data_identities']['experiment']
        assert any((o.get('file_sha256') == ticket['sha256'] and o.get('session_id') == sid for o in identity['source_origins']))
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        curve_calls = [c for c in producer_calls if c['tool'] == 'curve_fitting']
        chart_calls = [c for c in producer_calls if c['tool'] == 'create_chart']
        assert len(curve_calls) == 1 and curve_calls[0]['arguments'] == curve_receipt['arguments'] and (curve_calls[0]['data'] == curve)
        complete = {'case': case, 'original_csv_hex': raw.hex(), 'ticket': ticket, 'events': events, 'source_receipt': curve_receipt, 'source_result': curve, 'source_binding': binding, 'source_dispatch': curve_dispatch, 'source_dispatch_proof': curve_proof, 'source_raw_sha256': hashlib.sha256(detail_raw).hexdigest(), 'producer_calls': producer_calls, 'result_reads': result_reads, 'registered_artifacts': registered, 'state': state, 'main_calls': model.calls, 'main_audit_requests': model.audit_requests, 'auxiliary_audit_requests': auxiliary.audit_requests, 'saved': saved, 'answer': answer, 'refresh': refresh, 'provider_calls': 0, 'browser_visual': 'unassessed', 'static_png': 'controlled first failure'}
        if case == 'result_omitted':
            _save_chart_binding_probe('normal_' + case + '_before-observer.json', complete)
        if case == 'result_json':
            _save_chart_binding_probe('normal_' + case + '_before-observer.json', complete)
        if case in {'result_omitted', 'result_same'}:
            if case == 'result_omitted':
                proposals = [json.loads(call['function']['arguments']) for message in saved['messages'] if message.get('role') == 'assistant' for call in message.get('tool_calls', []) if call['function']['name'] == 'create_chart']
                assert len(proposals) == 1 and proposals[0] == model.args and ('data' not in proposals[0])
                assert len(curve_receipt['data_identities']) == 1
                accepted_arguments = deepcopy(proposals[0])
                assert len(chart_calls) == 1 and chart_calls[0]['arguments'] == accepted_arguments
            else:
                assert len(chart_calls) == 1 and chart_calls[0]['arguments'] == model.args
            assert result_reads and all((row.get('payload') == curve and row.get('resolved_dataset') == 'experiment' for row in result_reads))
            for row in result_reads:
                assert row['reference'] == model.args['result_ref'] and row['binding']['receipt_id'] == curve_receipt['id']
                assert row['binding']['result_sha256'] == curve_receipt['structured_result_sha256'] and row['binding']['data_identities'] == curve_receipt['data_identities']
            chart_receipt, = [r for r in actual_loop.context.analysis_state.tool_receipts if r['tool_name'] == 'create_chart']
            if case == 'result_omitted':
                assert chart_receipt['arguments'] == accepted_arguments == chart_calls[0]['arguments'] and chart_receipt['data_identities'] == curve_receipt['data_identities']
            else:
                assert chart_receipt['arguments'] == model.args and chart_receipt['data_identities'] == curve_receipt['data_identities']
            meta = metadata[0]
            chart = html[0]
            meta_raw = chart.with_suffix('.json').read_bytes()
            html_raw = chart.read_bytes()
            assert meta['result_binding']['receipt_id'] == curve_receipt['id'] and meta['result_binding']['result_sha256'] == curve_receipt['structured_result_sha256']
            assert meta['result_binding']['data_identities'] == curve_receipt['data_identities']
            assert all((meta['data_identity'][key] == identity[key] for key in ('version_id', 'fingerprint', 'source_fingerprint')))
            assert len(meta['figure']['data']) == 1 and meta['figure']['data'][0]['name'] == 'actual'
            assert meta['figure']['data'][0]['x'] == [p['x'] for p in curve['chart_data']]
            assert _chart_aggregation_values(meta['figure']['data'][0]['y']) == [p['actual'] for p in curve['chart_data']]
            html_text = html_raw.decode('utf-8')
            plot_start = re.search('Plotly\\.newPlot\\s*\\(\\s*"[^"]+"\\s*,\\s*', html_text)
            assert plot_start
            html_data, _ = json.JSONDecoder().raw_decode(html_text[plot_start.end():])
            assert html_data == meta['figure']['data']
            accepted, = [a for a in answer['artifact_refs'] if a['path'].endswith('/' + chart.name)]
            assert accepted['sha256'] == 'sha256:' + hashlib.sha256(html_raw).hexdigest()
            assert accepted['target']['receipt_id'] == chart_receipt['id'] and accepted['target']['parameters'] == registry.get(accepted['target']['tool']).effective_arguments(chart_receipt['arguments'])
            assert accepted['target']['data_identities'] == chart_receipt['data_identities']
            spans = [t for t in answer['render_trace'] if t['kind'] == 'artifact' and t['ref'] == accepted['id'] and (t['disposition'] == 'accepted')]
            assert spans and all((answer['body'][t['start']:t['end']] == span_text(answer, t) and chart.name in span_text(answer, t) for t in spans))
            assert len(auxiliary.audit_requests) == 1 and (not model.audit_requests)
            assert meta['static_image']['status'] == 'failed' and meta['static_image']['attempts'] == 1 and (meta['static_image']['exception_type'] == 'RuntimeError')
        elif case == 'result_mismatch':
            assert not chart_calls and result_reads
            failures = [row for row in result_reads if row.get('dataset') == 'not_loaded' and row.get('error_type') == 'ValueError']
            assert failures and all(("does not match result_ref source 'experiment'" in row['error'] for row in failures))
            issues = [m['tool_issue'] for m in actual_loop.messages if m.get('name') == 'create_chart' and m.get('tool_issue')]
            assert issues and all((issue['code'] == 'chart_result_source_invalid' and issue['fault_scope'] == 'call' and (issue['recoverability'] == 'correct_proposal') for issue in issues))
            assert answer and (not answer['artifact_refs'])
            complete.update(refusal_issues=issues)
        else:
            assert case == 'result_json' and (not chart_calls)
            issues = [message['tool_issue'] for message in actual_loop.messages if message.get('name') == 'create_chart' and message.get('tool_issue')]
            assert len(issues) == 1 and issues[0]['code'] == 'chart_source_conflict' and (issues[0]['phase'] == 'admission') and (issues[0]['fault_scope'] == 'call') and (issues[0]['recoverability'] == 'correct_proposal')
            failed_message = next((message for message in reversed(actual_loop.messages) if message.get('name') == 'create_chart' and message.get('tool_issue')))
            returned, _ = json.JSONDecoder().raw_decode(failed_message['content'])
            assert returned['code'] == 'chart_source_conflict' and returned['phase'] == 'admission' and (returned['fault_scope'] == 'call') and (returned['recoverability'] == 'correct_proposal')
            assert not html and (not any((r['tool_name'] == 'create_chart' for r in state['tool_receipts'])))
            complete.update(actual_chart_error=returned, refusal_issues=issues, private_messages=actual_loop.messages)
        if answer:
            answer_raw = (root / msg['answer_ref']['path']).read_bytes()
            assert 'sha256:' + hashlib.sha256(answer_raw).hexdigest() == msg['answer_ref']['sha256'] and json.loads(answer_raw) == answer
            assert 'sha256:' + hashlib.sha256(answer['body'].encode()).hexdigest() == answer['content_sha256'] == msg['answer_sha256']
            assert ''.join((value['text'] for kind, value in events if kind == 'text_delta')) == answer['body']
            assert any((m.get('answer_ref') == msg['answer_ref'] and m.get('content') == answer['body'] for m in refresh['messages']))
        _save_chart_binding_probe('normal_' + case + '_complete.json', complete)


def _original_blocked_count_chart(engine,tmp_path,monkeypatch,route,typ,fault=''):
 import data_agent.tools.visualization as v
 from data_agent.tools.data_io import load_data
 from data_agent.agent.publication.facts import load_receipt_result
 from tests.support.slice3_publication import _p1_original_call
 loop,cfg=engine;frame=_chart_aggregation_frame('count_empty')
 if fault=='sum':frame['amount']=[1]*len(frame)
 path=tmp_path/'source.csv';frame.to_csv(path,index=False);loaded,loaded_result=load_original_input(loop,path,'sales');assert loaded,loaded_result;p=_chart_aggregation_args('count_empty','sales');p.update(chart_type=typ,x_col='day' if typ=='line' else 'group',aggregation='sum' if fault=='sum' else 'count',purpose='evidence',scale_mode='raw')
 if typ=='stacked_bar':p['color_col']='segment'
 if fault=='sum':p['y_col']='amount'
 request(loop,'按原指定列的非缺失记录数绘图，零计数也保留；不能据此声称人数去重、坏表可分析或方法就绪。',[dict(kind='chart',scope=dict(datasets=['sales'],metrics=['user_id'],parameters=dict(chart_type=typ))),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0]
 _,preview,_=_p1_original_call(loop,route,'preview_data',{'name':'sales','n':5})
 assert preview['observation']['returned_rows']==5
 evidence_id='count_source_original'
 _,evidence,_=_p1_original_call(loop,route,'record_evidence_record',{'record_json':{
  'id':evidence_id,'claim':'当前原列的非缺失记录计数制图来源','dataset':'sales',
  'method':'preview_data','tool_calls':['preview_data'],'result_summary':'当前原表完整五行，计数零值保留',
  'limitations':['只描述当前列非缺失记录，不证明去重人数。'],'confidence':'medium'}})
 assert not evidence.get('error'),evidence
 # The finite reviewer knows the original title before any chart dispatch.
 loop.client.review_titles.add(p['title'])
 p['evidence_ids']=evidence_id
 def no_png(*a,**kw):raise RuntimeError('controlled first PNG failure;actual HTML retained')
 monkeypatch.setattr(v.go.Figure,'to_image',no_png);save=v._save_chart
 def original_result(fig,title,metadata):
  if fault=='value':fig.data[0].y=[9]*len(fig.data[0].y)
  if fault=='axis':fig.data[0].x=['wrong']*len(fig.data[0].x)
  if fault=='effective_count':metadata['aggregation_audit']['groups'][0]['valid_counts']['user_id']=9
  return save(fig,title,metadata)
 monkeypatch.setattr(v,'_save_chart',original_result)
 from tests.support.publication_runtime import native_tool_receipt
 rid,result=native_tool_receipt(loop,route,'create_chart',p)
 assert rid,result
 context,receipt,result,binding=load_receipt_result(session_id=loop.session_id,receipt_id=rid)
 root=cfg.sessions_resolved/loop.session_id;html=root/'charts'/Path(result['artifact_path']).name;meta=html.with_suffix('.json');original_meta=meta.read_bytes();original_html=html.read_bytes()
 _p1_original_call(loop,route,'describe_dataset',dict(name='sales'))
 if fault in {'missing_metadata','missing_html'}:
  source=meta if fault=='missing_metadata' else html;destination=tmp_path/('retained-original'+source.suffix)
  assert source.resolve().is_relative_to(tmp_path.resolve()) and destination.resolve().is_relative_to(tmp_path.resolve()) and not destination.exists();source.replace(destination)
 if fault=='metadata_bytes':(tmp_path/'metadata-before.json').write_bytes(original_meta);meta.write_bytes(original_meta+b'\n')
 snap=component_snapshot(loop);host=snap.as_dict();parts=[dict(kind='claim',ref=cid) for q in host['requirements'] for cid in q['claim_ids']]+[dict(kind='artifact',ref=aid) for q in host['requirements'] for aid in q.get('artifact_ids',[])]
 body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(encode(dict(schema=CURRENT_ANSWER_SCHEMA, sections=[dict(requirement_ids=[goal], parts=parts)]))).get('sections', []));answer=loop._accepted_answer
 (tmp_path/'original-count-delivery.json').write_text(json.dumps(dict(route=route,type=typ,fault=fault,receipt=receipt,result=result,answer=answer,original_metadata=json.loads(original_meta),html_sha256=hashlib.sha256(original_html).hexdigest(),Provider=0,remote_MCP=0),ensure_ascii=False,indent=2),encoding='utf-8')
 assert error is None
 assert any(c['value']==5 and c['target'].get('statistic')=='rows' for c in host['claims'])
 assert (answer['requirement_outcomes'][-1]['status']=='answered')==(not fault)
 if not fault:
  assert len(answer['artifact_refs'])==1
  metadata=json.loads(original_meta);assert [g['valid_counts']['user_id'] for g in metadata['aggregation_audit']['groups']]==[0,0,0]
  assert metadata['aggregation_audit']['count_semantics']=='original_column_nonmissing_entries; not distinct users'
 return answer


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('typ',['bar','line','stacked_bar','pie'])
def test_original_count_chart_cross_interface_quality_gate_keeps_exact_record_zeros(engine,tmp_path,monkeypatch,route,typ):
 _original_blocked_count_chart(engine,tmp_path,monkeypatch,route,typ)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['value','axis','effective_count','metadata_bytes','missing_metadata','missing_html','sum'])
def test_original_count_chart_proof_rejects_faults_and_other_method_preserving_rows(engine,tmp_path,monkeypatch,route,fault):
 _original_blocked_count_chart(engine,tmp_path,monkeypatch,route,'bar',fault)


def test_chart_source_caption_is_literal_and_unknown_metadata_grants_no_caption():
 from copy import deepcopy
 from html.parser import HTMLParser
 from data_agent.agent.publication.renderer import artifact_text
 import mistune
 source='<img src=x onerror=alert(1)>\n[unexpected](https://example.invalid)'
 version='v1<script>alert(2)</script>'
 artifact={'description':'Chart','path':'charts/c.html','session_id':'caption-owned','type':'chart',
  'target':{'tool':'create_chart','dataset':source,'data_identities':{source:{'version_id':version}}}}
 rendered=mistune.create_markdown(escape=False)(artifact_text(artifact))
 class Elements(HTMLParser):
  def __init__(self):super().__init__();self.tags=[];self.hrefs=[];self.text=[]
  def handle_starttag(self,tag,attrs):
   self.tags.append(tag)
   if tag=='a':self.hrefs.append(dict(attrs).get('href'))
  def handle_data(self,text):self.text.append(text)
 parsed=Elements();parsed.feed(rendered)
 assert not parsed.hrefs
 assert not any(tag in {'img','iframe'} for tag in parsed.tags)
 assert '<img src=x onerror=alert(1)>' in ''.join(parsed.text)
 assert '[unexpected](https://example.invalid)' in ''.join(parsed.text)
 assert version in ''.join(parsed.text)
 baseline='Chart'
 unknowns=[{}, {'tool':'create_chart','dataset':'source','data_identities':{}},
  {'tool':'create_chart','dataset':'source','data_identities':{'source':{'version_id':'v1'},'other':{'version_id':'v2'}}},
  {'tool':'create_chart','dataset':'source','data_identities':{'source':{'version_id':''}}},
  {'tool':'run_python','dataset':'source','data_identities':{'source':{'version_id':'v1'}}}]
 for target in unknowns:
  row=deepcopy(artifact);row['target']=target
  assert artifact_text(row)==baseline
 for kind in ('download','file'):
  row=deepcopy(artifact);row['type']=kind
  assert artifact_text(row)==baseline
