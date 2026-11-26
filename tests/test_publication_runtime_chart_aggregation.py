from tests.test_shared_contract_normal_chains import engine as detached_engine
"""Chart aggregation, grouped values, count modes, and group labels."""
from tests.support.publication_runtime import native_method_result
from tests.support.publication_inputs import persist_original_data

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

from tests.support.chart_publication import (
    _chart_aggregation_args,
    _chart_aggregation_frame,
    _chart_aggregation_values,
    save_chart_probe,
)
from tests.support.publication_runtime import _NativeProductModel, assert_native_failure
from tests.test_trusted_publication_semantics import engine


AGG_E=Path(os.environ.get('DATA_AGENT_S3_CHART_AGGREGATION_EVIDENCE','tmp/s3-chart-aggregation-20261014-r3/evidence'));AGG_E.mkdir(exist_ok=True)


_save_chart_aggregation_probe = partial(save_chart_probe, AGG_E)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['bar','line','pie','stacked_bar','count_text','count_numeric','count_empty','count_mixed'])
def test_cross_interface_aggregation_s3_chart_aggregation(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,cfg=engine;f=_chart_aggregation_frame(case);persist_original_data(loop,'aggregate_input',f);before=loop.context.workspace._publication_data_identity('aggregate_input');p=_chart_aggregation_args(case,'aggregate_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe stop before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary
 _save_chart_aggregation_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'result':r,'captured':captured,'before':before,'after':loop.context.workspace._publication_data_identity('aggregate_input'),'actual_chart_writes':0,'provider_calls':0})
 if case=='pie':
  assert not captured and json.loads(r)['error_code']=='unknown_pie_measure';return
 assert len(captured)==1,r
 t=captured[0]['figure']['data'][0];actual=_chart_aggregation_values(t['values'] if case=='pie' else t['y']);expected=([0,0,0] if case=='count_empty' else [2,1,1]) if case.startswith('count') else [5,None,0]
 assert actual==expected,{'actual':actual,'expected':expected}


@pytest.mark.parametrize('case', ['bar', 'line', 'pie', 'stacked_bar', 'count_text', 'count_numeric', 'count_empty', 'count_mixed'])
def test_normal_aggregation_user_chain_s3_chart_aggregation(detached_engine, monkeypatch, case):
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
        raise RuntimeError('controlled static renderer unavailable; actual HTML retained')
    monkeypatch.setattr(go.Figure, 'to_image', no_png)
    content = '加载上传文件，将其命名为experiment；按明确指定的聚合方式绘图，保留真实零、未知值和原始来源。'
    p = _chart_aggregation_args(case, 'experiment')
    f = _chart_aggregation_frame(case)
    raw = f.to_csv(index=False).encode('utf-8')

    class Model(_NativeProductModel):

        def chat(self, messages, system='', **kw):
            r = super().chat(messages, system=system, **kw)
            return r
    p.update(purpose='evidence', evidence_ids='$source_count')
    model = Model(content, 'experiment', 'create_chart', p, [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}], preparatory_calls=[('describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []})] if True else (), batch_actions=False, authorization_permissions='all')
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'chart_aggregate_' + case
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
    with use_agent_context(manager.get(sid).context):
        actual_frame = manager.get(sid).context.workspace.get('experiment')
    _save_chart_aggregation_probe('normal_' + case + '.json', {'case': case, 'input': p, 'raw_hex': raw.hex(), 'loaded_rows': actual_frame.to_dict('records') if actual_frame is not None else None, 'ticket': ticket, 'calls': model.calls, 'events': events, 'refresh': refresh, 'saved': saved, 'answer': answer, 'metadata': metadata, 'html': [str(z) for z in html], 'state': state, 'session_dir': str(root), 'provider_calls': 0, 'visual': 'unassessed', 'static_png': 'controlled first failure'})
    assert len(ends) == 1, events
    if case == 'pie':
        assert not html
        assert_native_failure(manager.get(sid), events, 'create_chart', answer)
        return
    assert ends[0]['status'] == 'completed', events
    assert len(html) == 1 and answer['requirement_outcomes'][0]['status'] == 'answered', events
    t = metadata[0]['figure']['data'][0]
    actual = _chart_aggregation_values(t['values'] if case == 'pie' else t['y'])
    expected = ([0, 0, 0] if case == 'count_empty' else [2, 1, 1]) if case.startswith('count') else [5, None, 0]
    assert actual == expected, {'actual': actual, 'expected': expected, 'loaded': actual_frame.to_dict('records') if actual_frame is not None else None}
    assert answer['body'] == saved['messages'][-1]['content'] == ends[0]['reply_content']
    audit = metadata[0]['aggregation_audit']
    assert [g['valid_counts'][p['y_col']] for g in audit['groups']] == ([0, 0, 0] if case == 'count_empty' else [2, 1, 1] if case.startswith('count') else [2, 0, 1])
    assert all(('有效观测数=' in s for s in t['text']))
    if not case.startswith('count'):
        assert audit['unknown_group_count'] == 1 and any(('未知不是0' in a.get('text', '') and __import__('re').search('amount\\s*有效观测数=0', a.get('text', '')) for a in metadata[0]['figure']['layout']['annotations']))
    if case == 'count_empty':
        original = (root / msg['answer_ref']['path']).read_bytes()
        app.config['agent_manager'] = AgentManager(client_factory=lambda **kw: object(), auxiliary_client_factory=lambda: object())
        with app.test_client() as http:
            cold = http.get('/api/sessions/' + sid).get_json()
        assert any((m.get('reply_id') == msg['reply_id'] and m.get('answer_ref') == msg['answer_ref'] and (m['content'] == answer['body']) for m in cold['messages']))
        assert read_answer(sid, msg['answer_ref']) == answer and (root / msg['answer_ref']['path']).read_bytes() == original


@pytest.mark.parametrize('typ',['line','bar'])
@pytest.mark.parametrize('mode',['raw','normalize','index100'])
@pytest.mark.parametrize('route',['direct','registry'])
def test_scale_control_s3_chart_aggregation(engine,monkeypatch,typ,mode,route):
 from data_agent.tools.registry import registry
 import data_agent.tools.visualization as v
 loop,_=engine;f=pd.DataFrame({'day':['2026-10-01','2026-10-02','2026-10-03'],'group':['A','B','C'],'amount':[2.,4.,-8.]});persist_original_data(loop,'scale_input',f);captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':metadata});raise RuntimeError('safe save interception')
 monkeypatch.setattr(v,'_save_chart',stop);p={'chart_type':typ,'data':'scale_input','x_col':'day' if typ=='line' else 'group','y_col':'amount','scale_mode':mode};r=native_method_result(loop,'create_chart',p,route=route).summary
 (AGG_E/('scale_'+typ+'_'+mode+'_'+route+'.json')).write_bytes(json.dumps({'input':p,'result':r,'captured':captured,'actual_chart_writes':0,'provider_calls':0},ensure_ascii=False,indent=2).encode())
 if typ=='bar' and mode=='index100':assert not captured and json.loads(r)['code']=='unsupported_scale_mode'
 else:assert len(captured)==1 and _chart_aggregation_values(captured[0]['figure']['data'][0]['y'])==({'raw':[2,4,-8],'normalize':[25,50,-100],'index100':[100,200,-400]}[mode])


@pytest.mark.parametrize('route',['direct','registry'])
def test_composite_labels_control_s3_chart_aggregation(engine,monkeypatch,route):
 from data_agent.tools.registry import registry
 import data_agent.tools.visualization as v
 loop,_=engine;f=pd.DataFrame({'region':['A | B','A',None,'null'],'segment':['C','B | C','X','X'],'amount':[2,3,4,5]});persist_original_data(loop,'label_input',f);captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':metadata});raise RuntimeError('safe save interception')
 monkeypatch.setattr(v,'_save_chart',stop);p={'chart_type':'bar','data':'label_input','label_columns':'region,segment','y_col':'amount'};r=native_method_result(loop,'create_chart',p,route=route).summary
 (AGG_E/('labels_'+route+'.json')).write_bytes(json.dumps({'input':p,'result':r,'captured':captured,'actual_chart_writes':0,'provider_calls':0},ensure_ascii=False,indent=2).encode());assert len(captured)==1,r
 t=captured[0]['figure']['data'][0];assert [json.loads(x) for x in t['x']]==[['A | B','C'],['A','B | C'],[None,'X'],['null','X']];assert _chart_aggregation_values(t['y'])==[2,3,4,5];assert loop.context.workspace.get('label_input').equals(f)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('typ',['bar','line','stacked_bar','pie'])
@pytest.mark.parametrize('case',['count_text','count_empty'])
def test_all_original_count_modes_s3_chart_aggregation(engine,monkeypatch,route,typ,case):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_chart_aggregation_frame(case);persist_original_data(loop,'count_input',f);p=_chart_aggregation_args(case,'count_input');p.update(chart_type=typ,x_col='day' if typ=='line' else 'group')
 if typ=='stacked_bar':p['color_col']='segment'
 captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':metadata});raise RuntimeError('safe interception')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary
 _save_chart_aggregation_probe('count_mode_'+typ+'_'+case+'_'+route+'.json',{'input':p,'result':r,'captured':captured,'actual_chart_writes':0,'provider_calls':0});assert len(captured)==1,r
 t=captured[0]['figure']['data'][0];assert _chart_aggregation_values(t['values'] if typ=='pie' else t['y'])==([0,0,0] if case=='count_empty' else [2,1,1])
 assert captured[0]['metadata']['aggregation_audit']['unknown_group_count']==0


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('typ',['bar','line','stacked_bar'])
@pytest.mark.parametrize('method',['sum','mean','median'])
def test_group_method_original_values_s3_chart_aggregation(engine,monkeypatch,route,typ,method):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_chart_aggregation_frame(typ);persist_original_data(loop,'methods_input',f);p=_chart_aggregation_args(typ,'methods_input');p['aggregation']=method;captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':metadata});raise RuntimeError('safe interception')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary
 _save_chart_aggregation_probe('method_'+typ+'_'+method+'_'+route+'.json',{'input':p,'result':r,'captured':captured,'actual_chart_writes':0,'provider_calls':0});assert len(captured)==1,r
 assert _chart_aggregation_values(captured[0]['figure']['data'][0]['y'])==[5 if method=='sum' else 2.5,None,0]
 assert [g['valid_counts']['amount'] for g in captured[0]['metadata']['aggregation_audit']['groups']]==[2,0,1]


STACKED_GROUPS_E=Path(os.environ.get('DATA_AGENT_S3_STACKED_GROUPS_EVIDENCE','tmp/s3-stacked-groups-20261014-r2/evidence'));STACKED_GROUPS_E.mkdir(exist_ok=True)


_S3_STACKED_GROUPS_CASES=['missing_color','complete_color']


_save_stacked_groups_probe = partial(save_chart_probe, STACKED_GROUPS_E)


def _stacked_groups_values(v):
 if isinstance(v,list):return v
 code={'i1':'b','i2':'h','i4':'i','i8':'q','u1':'B','u2':'H','u4':'I','u8':'Q','f4':'f','f8':'d'}[v['dtype']];b=base64.b64decode(v['bdata']);return list(struct.unpack('<'+code*(len(b)//struct.calcsize(code)),b))


def _stacked_groups_frame(case):return pd.DataFrame({'category':['A','B','A','B'],'amount':[10,20,100,200],'segment':['X','X',None,None] if case=='missing_color' else ['X','X','Y','Y']})


def _stacked_groups_args(case,name):return {'chart_type':'stacked_bar','data':name,'x_col':'category','y_col':'amount','color_col':'segment','aggregation':'sum','title':'All groups '+case}


def _check_stacked_groups(case,m):
 traces=m['figure']['data'];assert len(traces)==2 and all(len(_stacked_groups_values(t['y']))==2 for t in traces),traces;assert sorted(v for t in traces for v in _stacked_groups_values(t['y']))==[10,20,100,200]


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_STACKED_GROUPS_CASES)
def test_stacked_groups_cross_interfaces_s3_stacked_groups(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_stacked_groups_frame(case);persist_original_data(loop,'time_input',f);before=loop.context.workspace._publication_data_identity('time_input');p=_stacked_groups_args(case,'time_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary;_save_stacked_groups_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'before':before,'after':loop.context.workspace._publication_data_identity('time_input'),'actual_chart_writes':0,'provider_calls':0})
 if case=='exact_noagg':assert not captured and json.loads(r)['code']=='aggregation_required';return
 assert len(captured)==1,r;_check_stacked_groups(case,dict(captured[0]['metadata'],figure=captured[0]['figure']))


@pytest.mark.parametrize('case', _S3_STACKED_GROUPS_CASES)
def test_normal_stacked_groups_user_chain_s3_stacked_groups(detached_engine, monkeypatch, case):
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
    content = '加载上传文件，将其命名为experiment；按category绘制amount堆叠柱图，按segment分组求和，完整保留所有分组，包括缺失segment的记录。'
    p = _stacked_groups_args(case, 'experiment')
    raw = _stacked_groups_frame(case).to_csv(index=False).encode()

    class Model(_NativeProductModel):

        def chat(self, messages, system='', **kw):
            r = super().chat(messages, system=system, **kw)
            return r
    if case != 'exact_noagg':
        p.update(purpose='evidence', evidence_ids='$source_count')
    model = Model(content, 'experiment', 'create_chart', p, [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}], preparatory_calls=[('describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []})] if case != 'exact_noagg' else (), batch_actions=False, authorization_permissions='all')
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'stacked_groups_' + case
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
    _save_stacked_groups_probe('normal_' + case + '.json', {'case': case, 'input': p, 'raw_hex': raw.hex(), 'ticket': ticket, 'calls': model.calls, 'events': events, 'refresh': refresh, 'saved': saved, 'answer': answer, 'metadata': metadata, 'html': [str(z) for z in html], 'state': state, 'session_dir': str(root), 'provider_calls': 0, 'visual': 'unassessed'})
    assert len(ends) == 1, events
    if case == 'exact_noagg':
        assert not html
        assert_native_failure(manager.get(sid), events, 'create_chart', answer)
        return
    assert ends[0]['status'] == 'completed', events
    assert len(html) == 1 and answer['requirement_outcomes'][0]['status'] == 'answered', events
    _check_stacked_groups(case, metadata[0])
