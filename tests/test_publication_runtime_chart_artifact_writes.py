"""Chart artifact writes, rollback, collisions, and file identity."""

import base64
import hashlib
import io
import json
import os
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from data_agent.tools.registry import registry

from tests.support.chart_publication import save_chart_probe
from tests.support.publication_runtime import _NativeProductModel, assert_native_failure
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_tool_receipt
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


WRITE_E=Path(os.environ.get('DATA_AGENT_S3_CHART_WRITE_EVIDENCE','tmp/s3-chart-modes-20261014-r2/evidence-writes'));WRITE_E.mkdir(exist_ok=True)


_S3_WRITE_PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jf5cAAAAASUVORK5CYII=')


_save_chart_write_probe = partial(save_chart_probe, WRITE_E)


def _chart_write_files(root):return {p.relative_to(root).as_posix():p.read_bytes().hex() for p in root.rglob('*') if p.is_file() and (p.parent.name=='charts' or p.name=='artifacts.json')}


def _inject_chart_write_faults(monkeypatch,fault):
 import data_agent.tools.visualization as v
 import data_agent.utils.atomic_files as atomic
 import plotly.graph_objects as go
 fired=[];oldtext=Path.write_text;oldreplace=atomic.replace_file;oldhtml=go.Figure.write_html
 def matches(path):
  if fault=='manifest_after':return path.name=='artifacts.json' and any(x.get('type')=='chart' for x in json.loads(path.read_text(encoding='utf-8')))
  return path.parent.name=='charts' and path.suffix==('.html' if fault=='html_after' else '.json')
 def text(path,*a,**kw):
  value=oldtext(path,*a,**kw)
  if not fired and matches(path):fired.append(str(path));raise OSError('injected '+fault+' after write')
  return value
 def replace(source,destination,*a,**kw):
  value=oldreplace(source,destination,*a,**kw)
  if not fired and matches(destination):fired.append(str(destination));raise OSError('injected '+fault+' after replace')
  return value
 def html(fig,file,*a,**kw):
  value=oldhtml(fig,file,*a,**kw)
  if fault=='html_after' and not fired and isinstance(file,(str,Path)) and matches(Path(file)):fired.append(str(file));raise OSError('injected html after write')
  return value
 monkeypatch.setattr(Path,'write_text',text);monkeypatch.setattr(atomic,'replace_file',replace);monkeypatch.setattr(go.Figure,'write_html',html);monkeypatch.setattr(go.Figure,'to_image',lambda *a,**kw:_S3_WRITE_PNG)
 return fired


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['html_after','metadata_after','manifest_after'])
def test_chart_failure_rolls_back_across_interfaces_s3_chart_write(engine,monkeypatch,route,fault):
 import data_agent.tools.visualization as v
 from data_agent.session.history import session_charts_dir,list_artifacts
 loop,cfg=engine;persist_original_data(loop,'chart_input',pd.DataFrame({'group':['A','B'],'amount':[10,20]}));root=cfg.sessions_resolved/loop.session_id;session_charts_dir(loop.session_id);before=_chart_write_files(root);fired=_inject_chart_write_faults(monkeypatch,fault);p={'chart_type':'bar','data':'chart_input','x_col':'group','y_col':'amount','title':'Owned chart'};_,r=native_tool_receipt(loop,route,'create_chart',p,result_kind="tool");after=_chart_write_files(root)
 _save_chart_write_probe('persist_'+fault+'_'+route+'.json',{'input':p,'result':str(r),'before':before,'after':after,'fired':fired,'catalogue':v.get_chart_entries(loop.session_id),'manifest':list_artifacts(loop.session_id),'root':str(root),'provider_calls':0});assert fired;assert after==before,'Failed chart left durable _chart_write_files or manifest changes'


@pytest.mark.parametrize('route',['direct','registry'])
def test_chart_uuid_collision_does_not_overwrite_existing_s3_chart_write(engine,monkeypatch,route):
 import data_agent.tools.visualization as v
 from data_agent.session.history import session_charts_dir,register_artifact
 import plotly.graph_objects as go
 loop,cfg=engine;root=cfg.sessions_resolved/loop.session_id;charts=session_charts_dir(loop.session_id);persist_original_data(loop,'chart_input',pd.DataFrame({'group':['A','B'],'amount':[10,20]}));old=charts/'Owned_chart_aabbcc.html';old.write_bytes(go.Figure(go.Bar(x=['old'],y=[7])).to_html(include_plotlyjs='/static/js/plotly-3.5.0.min.js').encode());old.with_suffix('.json').write_bytes(b'{"old_metadata":true}');old.with_suffix('.png').write_bytes(_S3_WRITE_PNG);register_artifact(loop.session_id,'sessions/'+loop.session_id+'/charts/'+old.name,'chart','old');before=_chart_write_files(root);monkeypatch.setattr(v,'uuid',SimpleNamespace(uuid4=lambda:SimpleNamespace(hex='aabbcc')));monkeypatch.setattr(go.Figure,'to_image',lambda *a,**kw:_S3_WRITE_PNG);p={'chart_type':'bar','data':'chart_input','x_col':'group','y_col':'amount','title':'Owned chart'};_,r=native_tool_receipt(loop,route,'create_chart',p,result_kind="tool");after=_chart_write_files(root)
 _save_chart_write_probe('persist_collision_'+route+'.json',{'result':str(r),'before':before,'after':after,'root':str(root),'provider_calls':0});assert after==before,'New chart overwrote existing chart/metadata/manifest';assert r.is_error


@pytest.mark.parametrize('fault', ['metadata_after', 'manifest_after'])
def test_normal_chart_write_failure_user_chain_s3_chart_write(http_engine, monkeypatch, fault):
    import data_agent.tools.visualization as v
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _, cfg = http_engine
    fired = _inject_chart_write_faults(monkeypatch, fault)
    content = '加载上传文件，将其命名为experiment；绘制真实amount柱图，失败时不能留下可下载的半成品。'
    p = {'chart_type': 'bar', 'data': 'experiment', 'x_col': 'group', 'y_col': 'amount', 'title': 'Owned chart'}
    raw = b'group,amount\nA,10\nB,20\n'

    class Model(_NativeProductModel):

        def chat(self, messages, system='', **kw):
            r = super().chat(messages, system=system, **kw)
            return r
    model = Model(content, 'experiment', 'create_chart', p, [{'kind': 'chart', 'scope': {'datasets': ['experiment']}}], authorization_permissions='all')
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'chart_write_' + fault
    with app.test_client() as h:
        ticket = h.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        r = h.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in r.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = h.get('/api/sessions/' + sid).get_json()
        root = cfg.sessions_resolved / sid
        downloads = {q.name: h.get('/api/artifacts/sessions/' + sid + '/charts/' + q.name).status_code for q in (root / 'charts').glob('*.html')}
    saved = load_session(sid)
    msg = saved['messages'][-1]
    answer = read_answer(sid, msg['answer_ref']) if msg.get('answer_ref') else None
    state = json.loads((root / 'analysis_state.json').read_text(encoding='utf-8'))
    ends = [v for k, v in events if k == 'turn_end']
    before_md = _chart_write_files(root)
    _save_chart_write_probe('normal_persist_' + fault + '.json', {'input': p, 'raw_hex': raw.hex(), 'ticket': ticket, 'calls': model.calls, 'events': events, 'refresh': refresh, 'saved': saved, 'answer': answer, 'state': state, 'session_dir': str(root), 'fired': fired, 'files_after_chart_failure_before_md': before_md, 'downloads': downloads, 'catalogue': v.get_chart_entries(sid), 'provider_calls': 0, 'visual': 'unassessed'})
    assert fired
    assert_native_failure(manager.get(sid), events, 'create_chart', answer)
    assert not any((k.startswith('charts/') for k in before_md)) and (not downloads), 'Failed chart remains downloadable or enumerated'
    assert not v.get_chart_entries(sid)


@pytest.mark.parametrize('route',['direct','registry'])
def test_chart_png_write_failure_retains_html_without_residual_png_s3_chart_write(engine,monkeypatch,route):
 import data_agent.tools.visualization as v
 import data_agent.utils.atomic_files as atomic
 import plotly.graph_objects as go
 loop,cfg=engine;persist_original_data(loop,'chart_input',pd.DataFrame({'group':['A','B'],'amount':[10,20]}));fired=[];native=atomic.replace_file
 def replace(source,destination,*a,**kw):
  result=native(source,destination,*a,**kw)
  if destination.suffix=='.png' and not fired:fired.append(str(destination));raise OSError('injected PNG after replace')
  return result
 monkeypatch.setattr(atomic,'replace_file',replace);monkeypatch.setattr(go.Figure,'to_image',lambda *a,**kw:_S3_WRITE_PNG);p={'chart_type':'bar','data':'chart_input','x_col':'group','y_col':'amount','title':'PNG first failure'};_,r=native_tool_receipt(loop,route,'create_chart',p,result_kind="tool");charts=cfg.sessions_resolved/loop.session_id/'charts';metadata=json.loads(next(charts.glob('*.json')).read_text(encoding='utf-8'));assert fired and 'Chart saved:' in str(r) and len(list(charts.glob('*.html')))==1 and not list(charts.glob('*.png'));assert metadata['static_image']['status']=='failed' and metadata['static_image']['attempts']==1
 _save_chart_write_probe('png_after_'+route+'.json',{'result':str(r),'fired':fired,'files':_chart_write_files(cfg.sessions_resolved/loop.session_id),'metadata':metadata,'provider_calls':0})


def test_chart_concurrent_publications_keep_successful_manifests_after_failure_s3_chart_write(engine,monkeypatch):
 import data_agent.tools.visualization as v
 import data_agent.utils.atomic_files as atomic
 import plotly.graph_objects as go
 from concurrent.futures import ThreadPoolExecutor
 from data_agent.agent.context import use_agent_context
 from data_agent.session.history import list_artifacts
 loop,cfg=engine;persist_original_data(loop,'chart_input',pd.DataFrame({'group':['A','B'],'amount':[10,20]}));fired=[];native=atomic.replace_file
 def replace(source,destination,*a,**kw):
  result=native(source,destination,*a,**kw)
  if destination.name=='artifacts.json' and not fired and json.loads(destination.read_text(encoding='utf-8'))[-1].get('description')=='Fail chart':fired.append(str(destination));raise OSError('injected chart manifest after replace')
  return result
 monkeypatch.setattr(atomic,'replace_file',replace)
 def no_png(*a,**kw):raise RuntimeError('controlled first PNG failure')
 monkeypatch.setattr(go.Figure,'to_image',no_png)
 def run(title):
  # This witness targets the storage owner's concurrent atomic writes,
  # independently of request admission (covered above). It grants no model
  # execution or formal evidence by supplying an exploratory figure.
  with use_agent_context(loop.context):
   fig=go.Figure(go.Bar(x=['A','B'],y=[10,20]));fig.update_layout(title=title)
   try:return str(v._save_chart(fig,title,{'chart_type':'bar','dataset':'chart_input',
       'purpose':'exploratory','publication_level':'exploratory'}))
   except OSError as error:return str(error)
 titles=['Good1','Fail chart','Good2','Good3']
 with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(run,titles))
 root=cfg.sessions_resolved/loop.session_id;manifest=list_artifacts(loop.session_id);assert fired and sum('Chart saved:' in r for r in results)==3 and len(manifest)==3;assert {m['description'] for m in manifest}=={'Good1','Good2','Good3'} and len(list((root/'charts').glob('*.html')))==3 and not list((root/'charts').glob('Fail*'))
 for m in manifest:assert m['sha256']=='sha256:'+hashlib.sha256((root/'charts'/Path(m['path']).name).read_bytes()).hexdigest()
 _save_chart_write_probe('concurrent_manifest.json',{'titles':titles,'results':results,'fired':fired,'manifest':manifest,'root':str(root),'files':_chart_write_files(root),'provider_calls':0,'scope':'in-process original chart publications;not power loss/OS race/global app concurrency'})


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('title',['../escape','..\\escape','C:\\outside','GMV/订单数','普通标题'])
@pytest.mark.parametrize('writer',['original_preimage','current'])
def test_chart_display_title_never_becomes_file_path_s3_chart_write(engine,monkeypatch,route,title,writer):
 import ast
 import plotly.graph_objects as go
 import data_agent.tools.visualization as v
 import data_agent.utils.atomic_files as atomic
 loop,cfg=engine;persist_original_data(loop,'chart_input',pd.DataFrame({'group':['A','B'],'amount':[10,20]}));chosen=v._save_chart
 if writer=='original_preimage':
  original=Path('tmp/s3-chart-modes-20261014-r2/preimages/src/data_agent/tools/visualization.py')
  if not original.is_file():pytest.skip('Original chart writer preimage missing: '+str(original))
  raw=original.read_bytes();node=next(n for n in ast.parse(raw).body if isinstance(n,ast.FunctionDef) and n.name=='_save_chart');ns={};exec(compile(ast.Module(body=[node],type_ignores=[]),'original_writer_preimage','exec'),v.__dict__,ns);chosen=ns['_save_chart']
 targets=[];display=[];write_atomic=atomic.write_text_atomic
 def observe(fig,caption,metadata):display.append(fig.layout.title.text);return chosen(fig,caption,metadata)
 def stop_html(fig,file,*a,**kw):targets.append(str(file));raise OSError('safe interception before output write')
 def stop_atomic(path,text):
  if path.suffix=='.html':targets.append(str(path));raise OSError('safe interception before output write')
  # The current normal kernel persists request/dispatch JSON before drawing.
  assert path.resolve().is_relative_to((cfg.sessions_resolved/loop.session_id).resolve()) and path.suffix=='.json'
  return write_atomic(path,text)
 monkeypatch.setattr(v,'_save_chart',observe);monkeypatch.setattr(go.Figure,'write_html',stop_html);monkeypatch.setattr(atomic,'write_text_atomic',stop_atomic);p={'chart_type':'bar','data':'chart_input','x_col':'group','y_col':'amount','title':title};_,result=native_tool_receipt(loop,route,'create_chart',p,result_kind="tool");assert len(targets)==1 and display==[title];charts=(cfg.sessions_resolved/loop.session_id/'charts').resolve();bounded=Path(targets[0]).resolve().parent==charts;assert bounded==(writer=='current' or title=='普通标题');assert not list(charts.glob('*.html'))
 _save_chart_write_probe('title_'+writer+'_'+str(['../escape','..\\escape','C:\\outside','GMV/订单数','普通标题'].index(title))+'_'+route+'.json',{'input':p,'writer':writer,'target':targets[0],'display_title':display[0],'direct_owned_chart_child':bounded,'actual_writes':0,'result':str(result),'provider_calls':0,'original_probe_scope':'isolated original writer AST replay under current caller;not whole original source matrix'})
