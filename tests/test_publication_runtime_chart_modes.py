
from data_agent.session.history import committed_answer_refs
from tests.test_shared_contract_normal_chains import engine as detached_engine
"""Chart modes, finite values, and immutable rendering metadata."""
from tests.support.publication_runtime import native_method_result
from tests.support.publication_inputs import persist_original_data
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer

import base64
import hashlib
import io
import json
import math
import os
import struct
from copy import deepcopy
from functools import partial
from pathlib import Path

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA, encode
from data_agent.tools.registry import registry

from tests.support.chart_publication import save_chart_probe
from tests.support.publication_runtime import (
    _NativeProductModel,
    assert_native_call_refusal,
    assert_native_failure,
    request,
)
from tests.test_trusted_publication_semantics import engine, execute


MODES_E=Path(os.environ.get('DATA_AGENT_S3_CHART_MODES_EVIDENCE','tmp/s3-chart-modes-20261014-r2/evidence'));MODES_E.mkdir(exist_ok=True)


_S3_MODES_CASES=['heat_dup','heat_dup_y','heat_color','heat_aggregation','heat_finite','heat_ok','heat_constant','heat_yonly','histogram_multi','box_multi','pie_multi','stacked_bar_multi','histogram_single','box_single','pie_single','stacked_bar_single']


_S3_MODES_REFUSE={'heat_dup','heat_dup_y','heat_color','heat_aggregation','histogram_multi','box_multi','pie_multi','stacked_bar_multi'}


_save_chart_modes_probe = partial(save_chart_probe, MODES_E)


def _chart_modes_values(v):
 if isinstance(v,list):return v
 code={'i1':'b','i2':'h','i4':'i','i8':'q','u1':'B','u2':'H','u4':'I','u8':'Q','f4':'f','f8':'d'}[v['dtype']];b=base64.b64decode(v['bdata']);return [None if isinstance(x,float) and x!=x else x for x in struct.unpack('<'+code*(len(b)//struct.calcsize(code)),b)]


def _chart_modes_frame(case):
 f=pd.DataFrame({'a':[10,20,30,10,20,30],'b':[1,2,3,3,2,1],'c':[2,4,6,6,4,2],'segment':['X']*3+['Y']*3})
 if case=='heat_constant':f['a']=10
 if case=='heat_finite':f['a']=[10.,20.,float('inf'),40.,50.,60.];f['b']=[1.,float('nan'),3.,4.,5.,6.]
 return f


def _chart_modes_args(case,name):
 p={'chart_type':'heatmap','data':name,'x_col':'a','y_col':'b','title':'Original modes '+case}
 if case=='heat_dup':p['y_col']='a'
 if case=='heat_dup_y':p['y_col']='b,b'
 if case=='heat_color':p['color_col']='segment'
 if case=='heat_aggregation':p['aggregation']='mean'
 if case=='heat_yonly':p.update(x_col='',y_col='a,b')
 if not case.startswith('heat_'):
  typ=case.rsplit('_',1)[0];p.update(chart_type=typ,x_col='segment',y_col='b,c' if case.endswith('_multi') else 'b')
  if typ=='histogram':p['x_col']=''
  if typ=='pie':p['aggregation']='sum'
  if typ=='stacked_bar':p.update(x_col='a',color_col='segment',aggregation='sum')
 return p


def _check_chart_modes(case,m):
 t=m['figure']['data'][0]
 if case.startswith('heat_'):
  assert t['x']==['a','b'] and t['y']==['a','b'];z=_chart_modes_values(t['z']);z=[x for row in z for x in row] if z and isinstance(z[0],list) else z
  if case=='heat_constant':assert z==[None,None,None,1]
  elif case=='heat_finite':
   assert all(math.isclose(x,1,abs_tol=1e-12) for x in z);audit=m['correlation_audit'];assert audit['pairwise_counts']=={'a':{'a':5,'b':4},'b':{'a':4,'b':5}} and audit['columns']['a']['nonfinite_count']==1 and audit['columns']['b']['missing_count']==1
  else:assert all(math.isclose(x,y,abs_tol=1e-12) for x,y in zip(z,[1,0,0,1]))
 elif case=='histogram_single':assert _chart_modes_values(t['x'])==[1,2,3,3,2,1] and t['name']=='b'
 elif case=='box_single':assert _chart_modes_values(t['y'])==[1,2,3,3,2,1]
 elif case=='pie_single':assert _chart_modes_values(t['values'])==[6,6]
 else:assert len(m['figure']['data'])==2


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_MODES_CASES)
def test_modes_cross_interfaces_s3_chart_modes(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_chart_modes_frame(case);persist_original_data(loop,'mode_input',f);p=_chart_modes_args(case,'mode_input');captured=[];before=loop.context.workspace._publication_data_identity('mode_input')
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary
 _save_chart_modes_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'result':r,'captured':captured,'before':before,'after':loop.context.workspace._publication_data_identity('mode_input'),'actual_chart_writes':0,'provider_calls':0})
 if case in _S3_MODES_REFUSE:assert not captured,'Ignored or duplicate selector reached chart _save_chart_modes_probe';assert json.loads(r)['code']==({'heat_dup':'invalid_heatmap_measures','heat_dup_y':'invalid_heatmap_measures','heat_color':'unsupported_heatmap_parameters','heat_aggregation':'unsupported_heatmap_parameters'}.get(case,'single_chart_measure_required'));return
 assert len(captured)==1,r;_check_chart_modes(case,dict(captured[0]['metadata'],figure=captured[0]['figure']))


@pytest.mark.parametrize('case', ['heat_dup', 'heat_color', 'heat_finite', 'heat_ok', 'heat_constant', 'histogram_multi', 'histogram_single'])
def test_normal_modes_user_chain_s3_chart_modes(detached_engine, monkeypatch, case):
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
        raise RuntimeError('controlled first PNG failure;actual HTML retained')
    monkeypatch.setattr(go.Figure, 'to_image', no_png)
    content = '加载上传文件，将其命名为experiment；按明确参数展示所选列，颜色分组不得改成总体，多指标不得换为其他列；披露真实相关范围和未知。'
    p = _chart_modes_args(case, 'experiment')
    raw = _chart_modes_frame(case).to_csv(index=False).encode()

    class Model(_NativeProductModel):

        def chat(self, messages, system='', **kw):
            r = super().chat(messages, system=system, **kw)
            return r
    if case not in _S3_MODES_REFUSE:
        p.update(purpose='evidence', evidence_ids='$source_count')
    # The author names the chart and, when it binds the source count as evidence, that count too.
    specs = ([{'kind': 'chart', 'scope': {'datasets': ['experiment']}}] if case in _S3_MODES_REFUSE else [
        {'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'rows'}},
        {'kind': 'chart', 'scope': {'datasets': ['experiment']}}])
    model = Model(content, 'experiment', 'create_chart', p, specs, expected_result_available=case not in _S3_MODES_REFUSE and case != 'heat_finite', preparatory_calls=[('describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []})] if case not in _S3_MODES_REFUSE else (), batch_actions=False)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'chart_modes_' + case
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
    _save_chart_modes_probe('normal_' + case + '.json', {'case': case, 'input': p, 'raw_hex': raw.hex(), 'ticket': ticket, 'calls': model.calls, 'events': events, 'refresh': refresh, 'saved': saved, 'answer': answer, 'metadata': metadata, 'html': [str(z) for z in html], 'state': state, 'session_dir': str(root), 'provider_calls': 0, 'visual': 'unassessed', 'PNG': 'controlled first failure'})
    assert len(ends) == 1, events
    if case in _S3_MODES_REFUSE:
        assert not html
        code = {'heat_dup': 'invalid_heatmap_measures', 'heat_dup_y': 'invalid_heatmap_measures', 'heat_color': 'unsupported_heatmap_parameters', 'heat_aggregation': 'unsupported_heatmap_parameters', 'histogram_multi': 'single_chart_measure_required', 'box_multi': 'single_chart_measure_required', 'pie_multi': 'single_chart_measure_required', 'stacked_bar_multi': 'single_chart_measure_required'}[case]
        assert_native_call_refusal(manager.get(sid), events, 'create_chart', answer, code=code, arguments=p, original_request=content)
        return
    assert ends[0]['status'] == 'completed', events
    assert len(html) == 1 and answer['requirement_outcomes'][0]['status'] == ('partial' if case == 'heat_finite' else 'answered'), events
    _check_chart_modes(case, metadata[0])
    assert answer['body'] == saved['messages'][-1]['content'] == ends[0]['reply_content']


@pytest.mark.parametrize('stage',['collection','commit'])
def test_heatmap_metadata_immutable_range_proof_s3_chart_modes(engine,stage):
 from data_agent.agent.publication.products import collect_products
 loop,cfg=engine;persist_original_data(loop,'orders',_chart_modes_frame('heat_finite'));request(loop,'交付热图',{'kind':'chart','scope':{'datasets':['orders']}});rid,result=execute(loop,'create_chart',_chart_modes_args('heat_finite','orders'))
 assert result['completion_gap'] and result['correlation_audit']['pairwise_counts']['a']['b']==4
 path=cfg.sessions_resolved/loop.session_id/result['chart_metadata_ref'];raw=path.read_bytes();before=list(committed_answer_refs(loop.session_id))
 if stage=='commit':
  snap=component_snapshot(loop);host=snap.as_dict();proposal=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[r['id']],'parts':[{'kind':'artifact','ref':aid} for aid in r['artifact_ids']]} for r in host['requirements'] if not r['withdrawn']]});body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(proposal).get('sections', []));assert error is None;assert host['artifacts'][0]['target']['completion_gap'];path.write_bytes(raw+b' ');error=persist_component_answer(loop,{'role':'assistant'},body);assert error and committed_answer_refs(loop.session_id)==before
 else:
  path.write_bytes(raw+b' ');claims,artifacts,gaps,identities,effects=collect_products(loop.context.analysis_state,loop.session_id);assert not artifacts and any(g['code']=='chart_metadata' for g in gaps)
 _save_chart_modes_probe('metadata_tamper_'+stage+'.json',{'stage':stage,'result':result,'actual_metadata_path':str(path),'old_sha256':hashlib.sha256(raw).hexdigest(),'new_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'accepted_answers_unchanged':committed_answer_refs(loop.session_id)==before,'provider_calls':0})


FINITE_CHART_E=Path(os.environ.get('DATA_AGENT_S3_CHART_FINITE_EVIDENCE','tmp/s3-chart-finite-scope-20261014-r2/evidence'));FINITE_CHART_E.mkdir(exist_ok=True)


_S3_FINITE_CHART_CASES=['bar_nonfinite','scatter_nonfinite','histogram_nonfinite','bar_control','scatter_control','histogram_control']


_save_finite_chart_probe = partial(save_chart_probe, FINITE_CHART_E)


def _finite_chart_values(v):
 if isinstance(v,list):return v
 code={'i1':'b','i2':'h','i4':'i','i8':'q','u1':'B','u2':'H','u4':'I','u8':'q','f4':'f','f8':'d'}[v['dtype']];b=base64.b64decode(v['bdata']);return list(struct.unpack('<'+code*(len(b)//struct.calcsize(code)),b))


def _finite_chart_frame(case):return pd.DataFrame({'group':['A','A','B','C'],'input_value':[1.,2.,3.,4.],'amount':[10.,float('inf') if case.endswith('nonfinite') else 5.,20.,30.]})


def _finite_chart_args(case,name):
 typ=case.split('_',1)[0];p={'chart_type':typ,'data':name,'x_col':'group' if typ=='bar' else 'input_value' if typ=='scatter' else '', 'y_col':'amount','title':'Finite scope '+case}
 if typ=='bar':p['aggregation']='sum'
 return p


def _check_finite_chart(case,m):
 if case.endswith('nonfinite'):
  assert m.get('completion_gap',{}).get('status')=='evidence_insufficient','Nonfinite original scope silently reported complete'
  assert m.get('observation_audit',{}).get('columns',{}).get('amount',{}).get('nonfinite_count')==1,'Nonfinite exclusion not disclosed separately'
 else:assert not m.get('completion_gap')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',_S3_FINITE_CHART_CASES)
def test_finite_chart_cross_interfaces_s3_chart_finite(engine,monkeypatch,route,case):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_finite_chart_frame(case);persist_original_data(loop,'time_input',f);before=loop.context.workspace._publication_data_identity('time_input');p=_finite_chart_args(case,'time_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary;_save_finite_chart_probe(case+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'before':before,'after':loop.context.workspace._publication_data_identity('time_input'),'actual_chart_writes':0,'provider_calls':0})
 if case=='exact_noagg':assert not captured and json.loads(r)['code']=='aggregation_required';return
 assert len(captured)==1,r;_check_finite_chart(case,dict(captured[0]['metadata'],figure=captured[0]['figure']))


@pytest.mark.parametrize('case', _S3_FINITE_CHART_CASES)
def test_normal_finite_chart_user_chain_s3_chart_finite(detached_engine, monkeypatch, case):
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
    content = '加载上传文件，将其命名为experiment；绘制amount图，完整保留请求范围并如实披露非有限值造成的缺口，不能声称原范围全部完成。'
    p = _finite_chart_args(case, 'experiment')
    raw = _finite_chart_frame(case).to_csv(index=False).encode()

    class Model(_NativeProductModel):

        def chat(self, messages, system='', **kw):
            r = super().chat(messages, system=system, **kw)
            return r
    if case != 'exact_noagg':
        p.update(purpose='evidence', evidence_ids='$source_count')
    # The author names the chart and the source count it used as evidence (no product enters by a default role).
    specs = [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}] if case == 'exact_noagg' else [
        {'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'rows'}},
        {'kind': 'chart', 'scope': {'datasets': ['experiment']}}]
    model = Model(content, 'experiment', 'create_chart', p, specs, expected_result_available=not case.endswith('nonfinite'), preparatory_calls=[('describe_dataset', {'name': 'experiment', 'record_count': True, 'sum_columns': []})] if case != 'exact_noagg' else (), batch_actions=False)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'chart_finite_' + case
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
    _save_finite_chart_probe('normal_' + case + '.json', {'case': case, 'input': p, 'raw_hex': raw.hex(), 'ticket': ticket, 'calls': model.calls, 'events': events, 'refresh': refresh, 'saved': saved, 'answer': answer, 'metadata': metadata, 'html': [str(z) for z in html], 'state': state, 'session_dir': str(root), 'provider_calls': 0, 'visual': 'unassessed'})
    assert len(ends) == 1, events
    if case == 'exact_noagg':
        assert not html
        assert_native_failure(manager.get(sid), events, 'create_chart', answer)
        return
    assert ends[0]['status'] == 'completed', events
    assert len(html) == 1 and answer['requirement_outcomes'][0]['status'] == ('partial' if case.endswith('nonfinite') else 'answered'), events
    _check_finite_chart(case, metadata[0])


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('chart_type',['line','bar','stacked_bar','scatter','box','histogram','pie'])
@pytest.mark.parametrize('mode',['nonfinite','conversion_failed','missing'])
def test_actual_fields_range_s3_chart_finite(engine,monkeypatch,route,chart_type,mode):
 import data_agent.tools.visualization as v
 loop,_=engine;values=list(range(1,11));values[1]=float('inf') if mode=='nonfinite' else 'bad-value' if mode=='conversion_failed' else None
 f=pd.DataFrame({'group':['A']*5+['B']*5,'segment':['X','Y']*5,'when':pd.date_range('2026-10-01',periods=10).astype(str),'input_value':list(range(1,11)),'amount':values});p={'chart_type':chart_type,'data':'scope_input','x_col':'when' if chart_type=='line' else 'input_value' if chart_type=='scatter' else '' if chart_type=='histogram' else 'group','y_col':'amount','title':'Actual selected fields'}
 if chart_type in {'line','bar','stacked_bar','pie'}:p['aggregation']='sum'
 if chart_type=='stacked_bar':p['color_col']='segment'
 persist_original_data(loop,'scope_input',f);before=loop.context.workspace._publication_data_identity('scope_input');captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);r=native_method_result(loop,'create_chart',p,route=route).summary;_save_finite_chart_probe('range_'+chart_type+'_'+mode+'_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'before':before,'after':loop.context.workspace._publication_data_identity('scope_input'),'actual_chart_writes':0,'provider_calls':0});assert len(captured)==1,r;m=captured[0]['metadata'];audit=m['observation_audit'];col=audit['columns']['amount'];assert col=={'source_rows':10,'missing_count':int(mode=='missing'),'non_numeric_count':int(mode=='conversion_failed'),'nonfinite_count':int(mode=='nonfinite'),'finite_count':9};assert set(audit['columns'])==({'input_value','amount'} if chart_type=='scatter' else {'amount'});assert audit['joint_unusable_numeric_rows']==int(mode!='missing');assert bool(m.get('completion_gap'))==(mode!='missing');assert any('实际数值范围' in z['text'] for z in captured[0]['figure']['layout']['annotations'])


@pytest.mark.parametrize('route',['direct','registry'])
def test_count_nonfinite_entries_remains_count_s3_chart_finite(engine,monkeypatch,route):
 import data_agent.tools.visualization as v
 loop,_=engine;f=_finite_chart_frame('bar_nonfinite');persist_original_data(loop,'count_input',f);captured=[]
 def stop(fig,title,metadata):captured.append({'figure':json.loads(fig.to_json()),'metadata':deepcopy(metadata)});raise RuntimeError('safe interception before chart write')
 monkeypatch.setattr(v,'_save_chart',stop);p={'chart_type':'bar','data':'count_input','x_col':'group','y_col':'amount','aggregation':'count'};r=native_method_result(loop,'create_chart',p,route=route).summary;_save_finite_chart_probe('count_nonfinite_'+route+'.json',{'input':p,'rows':f.to_dict('records'),'captured':captured,'result':str(r),'actual_chart_writes':0,'provider_calls':0});assert len(captured)==1,r;m=captured[0]['metadata'];assert _finite_chart_values(captured[0]['figure']['data'][0]['y'])==[2,1,1] and not m.get('completion_gap');assert m['aggregation_audit']['count_semantics'].startswith('original_column_nonmissing')


@pytest.mark.parametrize('stage',['collection','commit'])
@pytest.mark.parametrize('chart_type',['bar','scatter','histogram'])
def test_finite_chart_metadata_proof_s3_chart_finite(engine,monkeypatch,stage,chart_type):
 from data_agent.agent.publication.products import collect_products
 import plotly.graph_objects as go
 def no_png(*a,**kw):raise RuntimeError('controlled original first PNG failure')
 monkeypatch.setattr(go.Figure,'to_image',no_png);loop,cfg=engine;case=chart_type+'_nonfinite';persist_original_data(loop,'orders',_finite_chart_frame(case));request(loop,'交付原范围图表',{'kind':'chart','scope':{'datasets':['orders']}});rid,result=execute(loop,'create_chart',_finite_chart_args(case,'orders'));assert result['completion_gap'] and result['observation_audit']['columns']['amount']['nonfinite_count']==1;path=cfg.sessions_resolved/loop.session_id/result['chart_metadata_ref'];raw=path.read_bytes();before=list(committed_answer_refs(loop.session_id))
 if stage=='commit':
  snap=component_snapshot(loop);host=snap.as_dict();proposal=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[r['id']],'parts':[{'kind':'artifact','ref':aid} for aid in r['artifact_ids']]} for r in host['requirements'] if not r['withdrawn']]});body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(proposal).get('sections', []));assert error is None;assert host['artifacts'][0]['target']['completion_gap'];path.write_bytes(raw+b' ');error=persist_component_answer(loop,{'role':'assistant'},body);assert error and committed_answer_refs(loop.session_id)==before
 else:
  path.write_bytes(raw+b' ');claims,artifacts,gaps,identities,effects=collect_products(loop.context.analysis_state,loop.session_id);assert not artifacts and any(g['code']=='chart_metadata' for g in gaps)
 _save_finite_chart_probe('tamper_'+chart_type+'_'+stage+'.json',{'input':_finite_chart_args(case,'orders'),'stage':stage,'result':result,'actual_metadata_path':str(path),'old_sha256':hashlib.sha256(raw).hexdigest(),'new_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'accepted_answers_unchanged':committed_answer_refs(loop.session_id)==before,'provider_calls':0})
