from tests.support.component_drafts import model_product_slots
from tests.test_shared_contract_normal_chains import engine as detached_engine
"""Chart failure evidence, original request bindings, and visible reasons."""
from data_agent.agent import operation_effects

import base64
import io
import json
import os
import struct
from copy import deepcopy
from functools import partial
from pathlib import Path

import pandas as pd
import pytest

from data_agent.tools.registry import registry

from tests.support.chart_publication import save_chart_probe
from tests.support.publication_runtime import _NativeProductModel, assert_native_call_refusal
from tests.support.source_units import unit_request as request
from tests.support.publication_runtime import native_tool_receipt
from tests.support.publication_inputs import persist_original_data
from tests.test_trusted_publication_semantics import engine


CHART_ERROR_E=Path(os.environ.get('DATA_AGENT_S3_CHART_ERROR_EVIDENCE','tmp/s3-chart-error-delivery-20261014-r3/evidence-promoted'));CHART_ERROR_E.mkdir(exist_ok=True)


_S3_CHART_ERROR_CASES=['scatter_incomplete','heat_aggregation','histogram_multi']


_save_chart_error_probe = partial(save_chart_probe, CHART_ERROR_E)


def _chart_error_frame(case):return pd.DataFrame({'a':[1,2,3],'b':[10,20,30],'c':[100,200,300]})


def _chart_error_args(case,name):
 p={'chart_type':'scatter','data':name,'x_col':'c','title':'Known typed rejection'}
 if case=='heat_aggregation':p.update(chart_type='heatmap',x_col='a',y_col='b',aggregation='mean')
 if case=='histogram_multi':p.update(chart_type='histogram',x_col='',y_col='b,c')
 return p


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_CHART_ERROR_CASES)
def test_s3_chart_error_actual_method_and_native_field_admission_agree(engine,route,case):
 from data_agent.tools.visualization import create_chart
 loop,cfg=engine;persist_original_data(loop,'error_input',_chart_error_frame(case))
 args=_chart_error_args(case,'error_input')
 request(loop,'Create exactly the requested chart axes; retain a specific method refusal.',{'kind':'chart','scope':{'datasets':['error_input']}})
 _,original=native_tool_receipt(loop,route,'create_chart',args)
 codes={'scatter_incomplete':'incomplete_scatter_axes','heat_aggregation':'unsupported_heatmap_parameters','histogram_multi':'single_chart_measure_required'}
 assert original['code']==codes[case] and original['phase']=='admission'
 assert original['recoverability']=='correct_proposal'
 request(loop,'Create exactly the requested chart axes; retain a specific method refusal.',{'kind':'chart','scope':{'datasets':['error_input']}})
 rid,refusal=native_tool_receipt(loop,route,'create_chart',args)
 assert not rid and refusal['code']==codes[case] and refusal['fault_scope']=='call'
 assert refusal['recoverability']=='correct_proposal'
 assert not any(r['tool_name']=='create_chart' for r in loop.context.analysis_state.tool_receipts)
 _save_chart_error_probe('record_'+case+'_'+route+'.json',{'input':args,'original_error':original,
     'admission_refusal':refusal,'receipts':loop.context.analysis_state.tool_receipts,'Provider':0})


@pytest.mark.parametrize('case', _S3_CHART_ERROR_CASES + ['scatter_independent'])
def test_s3_chart_error_normal_rejection_reason_reaches_final_answer(detached_engine, monkeypatch, case):
    import plotly.graph_objects as go
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _, cfg = detached_engine

    def no_png(*a, **kw):
        raise RuntimeError('controlled first PNG failure;HTML retained')
    monkeypatch.setattr(go.Figure, 'to_image', no_png)
    content = '加载上传文件，将其命名为experiment；严格按我明确指定的轴列和指标绘图，不得改选其他列。'
    p = _chart_error_args(case, 'experiment')
    p.update({'y_col': 'b'} if case == 'scatter_independent' else {})
    raw = _chart_error_frame(case).to_csv(index=False).encode()

    class Model(_NativeProductModel):

        def __init__(self, *args, **kwargs):
            super().__init__(*args, batch_actions=False, **kwargs, authorization_permissions='all')

        def chat(self, messages, system='', **kw):
            from tests.support.execution_authorization import is_authorization_request
            if not is_authorization_request(kw.get('tools')) and '</accepted_answer_contract>\n' in system and self.actions and (self.actions[0][0] == 'create_chart'):
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                candidates = [p for p in model_product_slots(view).values() if p['kind'] == 'claim' and p.get('target', {}).get('tool') == 'describe_dataset' and (p['target'].get('dataset') == 'experiment')]
                if candidates:
                    self.args.update(purpose='evidence', evidence_ids=candidates[0]['ref'])
            r = super().chat(messages, system=system, **kw)
            return r
    first_arguments = _chart_error_args('scatter_incomplete', 'experiment') if case == 'scatter_independent' else p
    model = Model(content, 'experiment', 'create_chart', first_arguments, [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}], expected_result_available=False, authorization_permissions=('tool_search', 'load_data', 'start_analysis', 'create_chart'))
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'chart_error_' + case
    with app.test_client() as h:
        ticket = h.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        r = h.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = h.get('/api/sessions/' + sid).get_json()
    root = cfg.sessions_resolved / sid
    saved = load_session(sid)
    msg = saved['messages'][-1]
    answer = read_answer(sid, msg['answer_ref']) if msg.get('answer_ref') else None
    html = list((root / 'charts').glob('*.html'))
    metadata = [json.loads(z.with_suffix('.json').read_text(encoding='utf-8')) for z in html]
    state = json.loads((root / 'analysis_state.json').read_text(encoding='utf-8'))
    ends = [v for k, v in events if k == 'turn_end']
    _save_chart_error_probe('normal_' + case + '.json', {'case': case, 'input': first_arguments, 'independent_success_input': p, 'raw_hex': raw.hex(), 'ticket': ticket, 'calls': model.calls, 'events': events, 'refresh': refresh, 'saved': saved, 'answer': answer, 'metadata': metadata, 'html': [str(z) for z in html], 'state': state, 'session_dir': str(root), 'provider_calls': 0, 'visual': 'unassessed'})
    assert not html
    code = {'scatter_incomplete': 'incomplete_scatter_axes', 'scatter_independent': 'incomplete_scatter_axes', 'heat_aggregation': 'unsupported_heatmap_parameters', 'histogram_multi': 'single_chart_measure_required'}[case]
    assert_native_call_refusal(manager.get(sid), events, 'create_chart', answer, code=code, arguments=first_arguments, original_request=content)
    assert len(model.audit_requests) == len(model.authorization_requests) == 1
    if case != 'scatter_independent':
        return
    failed_loop = manager.get(sid)
    failed_state = failed_loop.context.analysis_state.to_dict()
    sid = sid + '_new'
    model = Model(content, 'experiment', 'create_chart', p, [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}], [('describe_dataset', {'name': 'experiment'})], authorization_permissions=('tool_search', 'load_data', 'start_analysis', 'create_chart', 'describe_dataset'), product_filters=[{'kind': 'artifact', 'tool': 'create_chart', 'dataset': 'experiment'}])
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        reply = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        later = [(chunk.split('\n', 1)[0][7:], json.loads(chunk.split('\ndata: ', 1)[1])) for chunk in reply.get_data(as_text=True).split('\n\n') if chunk.startswith('event:')]
        independent_refresh = http.get('/api/sessions/' + sid).get_json()
    assert failed_loop.context.analysis_state.to_dict() == failed_state
    root = cfg.sessions_resolved / sid
    saved = load_session(sid)
    answer = read_answer(sid, saved['messages'][-1]['answer_ref'])
    html = list((root / 'charts').glob('*.html'))
    assert [value['status'] for kind, value in later if kind == 'turn_end'] == ['completed'] and len(html) == 1
    assert answer['requirement_outcomes'][0]['status'] == 'answered' and model.calls.count('create_chart') == 1
    metadata = json.loads(html[0].with_suffix('.json').read_text('utf-8'))
    figure = metadata['figure']
    assert len(figure['data']) == 1 and figure['data'][0]['type'] == 'scatter'
    assert answer['body'] == saved['messages'][-1]['content'] == independent_refresh['messages'][-1]['content']
    trace = figure['data'][0]

    def values(value):
        if isinstance(value, list):
            return value
        c = {'i1': 'b', 'i2': 'h', 'i4': 'i', 'i8': 'q', 'f8': 'd'}[value['dtype']]
        data = base64.b64decode(value['bdata'])
        return list(struct.unpack('<' + c * (len(data) // struct.calcsize(c)), data))
    assert values(trace['x']) == [100, 200, 300] and values(trace['y']) == [10, 20, 30]
    assert len(model.audit_requests) == len(model.authorization_requests) == 1
    _save_chart_error_probe('normal_independent_success.json', {'events': later, 'saved': saved, 'answer': answer, 'metadata': metadata, 'failed_state_unchanged': True, 'Provider': 0})
