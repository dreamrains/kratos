"""Original file, chart, operation, and native answer targets with exact rollback."""

import io
import json
from copy import deepcopy
from pathlib import Path

import pytest

from data_agent.tools.registry import registry

from tests.support.publication_records import (
    _answer_targets_invoke,
    _current_record_author,
    record_disk_snapshot as _answer_targets_disk,
)
from tests.support.publication_runtime import _NativeProductModel, request
from tests.test_publication_runtime_extensions import _mcp_config_setup
from tests.test_trusted_publication_semantics import engine, execute


_answer_targets_out=Path('tmp/s3-answer-targets-20261013-r1')


_answer_targets_routes=['owner'];_answer_targets_modes=['ok','before_save','after_save','after_replace','readback']


def _answer_targets_capture(cfg,n,v):
 folder=_answer_targets_out/'evidence'/cfg.sessions_resolved.parents[1].name;folder.mkdir(parents=True,exist_ok=True);(folder/(n+'.json')).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8');return folder


def _answer_targets_setup(engine,tmp_path,monkeypatch):
 from data_agent.agent.publication.runtime import collect_products
 cfg,*_=_mcp_config_setup(engine,tmp_path,monkeypatch);loop=engine[0];state=loop.context.analysis_state
 request(loop,'计算amount均值与合计',[{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':q}} for q in ['mean','sum']]);loop._auto_save();execute(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']});claims,*_=collect_products(state,loop.session_id);mean=next(c for c in claims if c['target'].get('metric')=='amount' and c['target'].get('statistic')=='mean');total=next(c for c in claims if c['target'].get('metric')=='amount' and c['target'].get('statistic')=='sum');deliveries=sorted(state.answer_requirements[0]['necessary_deliveries'],key=lambda d:0 if d['scope']['quantity']=='mean' else 1);p={'requirement_revision':state.requirement_revision,'bindings':[{'delivery_id':deliveries[0]['id'],'catalogue_ids':[mean['id']]}]};return cfg,loop,p,mean,total,deliveries


@pytest.mark.parametrize('route',_answer_targets_routes)
@pytest.mark.parametrize('mode',_answer_targets_modes)
def test_target_persistence_exact_rollback_s3_answer_targets(engine,tmp_path,monkeypatch,route,mode):
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.session import history
    from data_agent.utils import atomic_files
    from tests.test_shared_contract_normal_chains import _answer, _cold_refresh_export, _events, _raw

    assert route == 'owner' and registry.get('record_answer_targets') is None
    _, cfg = engine
    original = '计算amount均值与合计'
    prompt = original + '。\n加载附件，将其命名为orders。\n分析文件: orders.csv'
    source = _raw('orders-v1.csv')
    sid = 'target_commit_' + mode
    root = cfg.sessions_resolved / sid
    model, reviewer, app, manager, sdk = _current_record_author(
        [('start_analysis', {'datasets': ['orders']}),
         ('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})],
        lambda row: row['kind'] == 'claim' and row.get('target', {}).get('statistic') in {'mean', 'sum'})
    fired, observations = [], []
    commit = history.commit_accepted_answer
    save, replace = AnalysisSessionState.save, atomic_files.replace_file

    def disk():
        paths = [root / name for name in ('conversation.json', 'conversation.jsonl', 'meta.json',
                                         'analysis_state.json', 'artifacts.json')]
        paths.extend((root / 'analyses').glob('answer_*.json'))
        return {path.relative_to(root).as_posix(): path.read_bytes().hex() for path in paths if path.exists()}

    def save_fault(state, **kwargs):
        if mode == 'before_save' and not fired:
            fired.append(mode)
            raise OSError('before accepted state save')
        path = save(state, **kwargs)
        if mode == 'after_save' and not fired:
            fired.append(mode)
            raise OSError('after accepted state save')
        if mode == 'readback' and not fired:
            fired.append(mode)
            atomic_files.write_text_atomic(path, '{"corrupted":true}')
        return path

    def replace_fault(source_file, destination, **kwargs):
        replace(source_file, destination, **kwargs)
        if mode == 'after_replace' and destination.name == 'analysis_state.json' and not fired:
            fired.append(mode)
            raise OSError('after accepted state replacement')

    def observe(session_id, messages, message, state, answer, history_view, metadata):
        before, before_disk = deepcopy(state.to_dict()), disk()
        try:
            with monkeypatch.context() as fault:
                fault.setattr(AnalysisSessionState, 'save', save_fault)
                fault.setattr(atomic_files, 'replace_file', replace_fault)
                return commit(session_id, messages, message, state, answer, history_view, metadata)
        finally:
            observations.append((before, before_disk, deepcopy(state.to_dict()), disk(), answer))

    monkeypatch.setattr(history, 'commit_accepted_answer', observe)
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO(source), 'orders.csv')})
        assert upload.status_code == 200
        model.tickets = {'orders': upload.get_json()}
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompt,
                                                      'uploads': list(model.tickets.values())}))
        if mode == 'ok':
            _, reply, saved = _answer(http, manager, sid, events)
    (before, before_disk, after, after_disk, answer), = observations
    accepted = {part['ref'] for part in answer['render_trace']
                if part['kind'] == 'claim' and part['disposition'] == 'accepted'}
    assert {c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in accepted} == {15, 180}
    assert before['answer_requirements'] == after['answer_requirements']
    if mode == 'ok':
        assert not fired and answer == saved and len(after['accepted_answers']) == len(before['accepted_answers']) + 1
        assert all(row['status'] == 'answered' for row in saved['requirement_outcomes'])
        _cold_refresh_export(cfg, sid, reply, saved)
    else:
        assert fired == [mode] and before == after and before_disk == after_disk
        assert not any(row.get('answer_ref') for row in history.load_session(sid)['messages'])
        assert any(name == 'error' for name, _ in events)
    (tmp_path / 'target-persistence.json').write_text(json.dumps({
        'original': original, 'prompt': prompt, 'candidate': answer, 'before': before, 'after': after,
        'before_disk': before_disk, 'after_disk': after_disk, 'events': events, 'fired': fired,
    }, ensure_ascii=False), encoding='utf8')


@pytest.mark.parametrize('route',_answer_targets_routes)
def test_target_idempotent_does_not_save_or_bump_revision_s3_answer_targets(engine,tmp_path,monkeypatch,route):
 cfg,loop,p,*_=_answer_targets_setup(engine,tmp_path,monkeypatch);first=_answer_targets_invoke(loop,p,route);p['requirement_revision']=loop.context.analysis_state.requirement_revision;before=deepcopy(loop.context.analysis_state.to_dict());root=cfg.sessions_resolved/loop.session_id;before_disk=_answer_targets_disk(root)
 def reject_save():raise AssertionError('idempotent binding unexpectedly saved')
 monkeypatch.setattr(loop.context.analysis_state,'save',reject_save);result=_answer_targets_invoke(loop,p,route);after=deepcopy(loop.context.analysis_state.to_dict());after_disk=_answer_targets_disk(root);_answer_targets_capture(cfg,'idempotent_'+route,{'route':route,'payload':p,'first':first,'result':result,'before_state':before,'after_state':after,'before_disk':before_disk,'after_disk':after_disk,'provider_calls':0});assert result['status']=='host_verified_bindings' and before==after and before_disk==after_disk


@pytest.mark.parametrize('route',_answer_targets_routes)
@pytest.mark.parametrize('case',['revision','boolean_revision','duplicate_delivery','unknown_catalogue','wrong_metric','late_bad','stale_version','origin','foreign_dataset','duplicate_catalogue','extra_value'])
def test_target_original_guards_preserve_canonical_requirements_s3_answer_targets(engine,tmp_path,monkeypatch,route,case):
 import pandas as pd
 from data_agent.agent.publication.runtime import collect_products
 from data_agent.session.history import save_session
 cfg,loop,p,mean,total,deliveries=_answer_targets_setup(engine,tmp_path,monkeypatch)
 if case=='revision':p['requirement_revision']-=1
 elif case=='boolean_revision':p['requirement_revision']=True
 elif case=='duplicate_delivery':p['bindings'].append(deepcopy(p['bindings'][0]))
 elif case=='unknown_catalogue':p['bindings'][0]['catalogue_ids']=['outside-catalogue']
 elif case=='wrong_metric':p['bindings'][0]['catalogue_ids']=[total['id']]
 elif case=='late_bad':p['bindings'].append({'delivery_id':deliveries[1]['id'],'catalogue_ids':['outside-catalogue']})
 elif case=='stale_version':loop.context.workspace.add('orders',pd.DataFrame({'amount':[999]}))
 elif case=='origin':
  messages=deepcopy(loop.messages);messages[-1]['content']='被改写的原需求';save_session(messages,loop.session_id,merge_protect=False)
 elif case=='foreign_dataset':
  loop.context.workspace.add('other',pd.DataFrame({'amount':[10,20,30]}));loop._auto_save();execute(loop,'describe_dataset',{'name':'other'});claims,*_=collect_products(loop.context.analysis_state,loop.session_id);p['bindings'][0]['catalogue_ids']=[next(c['id'] for c in claims if c['scope']['dataset']=='other' and c['target'].get('statistic')=='mean')]
 elif case=='duplicate_catalogue':p['bindings'][0]['catalogue_ids']*=2
 else:p['bindings'][0]['value']=999
 before=deepcopy(loop.context.analysis_state.to_dict());root=cfg.sessions_resolved/loop.session_id;before_disk=_answer_targets_disk(root);result=None;error=None
 try:result=_answer_targets_invoke(loop,p,route)
 except Exception as exc:error={'type':type(exc).__name__,'message':str(exc)}
 after=deepcopy(loop.context.analysis_state.to_dict());after_disk=_answer_targets_disk(root);_answer_targets_capture(cfg,'guard_'+case+'_'+route,{'case':case,'route':route,'payload':p,'result':result,'exception':error,'before_state':before,'after_state':after,'before_disk':before_disk,'after_disk':after_disk,'provider_calls':0});assert error or result.get('error');assert before==after and before_disk==after_disk


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('product',['file_table','chart','operation'])
def test_target_original_file_chart_and_operation_catalogue_selection(engine,tmp_path,monkeypatch,route,product):
    from data_agent.agent.publication.runtime import collect_products
    from tests.support.publication_runtime import snapshot_for_turn
    from data_agent.agent.publication.deliveries import catalogue
    from tests.test_publication_runtime_files import _file_spec
    loop,cfg=engine;monkeypatch.setattr(cfg,'project_dir',tmp_path/'project');cfg.project_resolved.mkdir(parents=True,exist_ok=True)
    if product=='file_table':
        (cfg.project_resolved/'input.txt').write_text('alpha\nbeta\n',encoding='utf-8');tool='read_file';args={'path':'input.txt','limit':1};spec=_file_spec(**args)
    elif product=='chart':tool='create_chart';args={'data':'orders','chart_type':'bar','x_col':'day','y_col':'amount','title':'Original target chart'};spec={'kind':'chart','scope':{'datasets':['orders']}}
    else:tool='write_file';args={'path':'original.txt','content':'original bytes'};spec={'kind':'operation','scope':{'operation':{'action':tool,'arguments':args}}}
    request(loop,'选择原文件/图表/操作的精确宿主目录ID，不授予数据事实。',spec);execute(loop,tool,args)
    claims,artifacts,_,_,effects=collect_products(loop.context.analysis_state,loop.session_id);rows=catalogue(claims,artifacts,effects);delivery=loop.context.analysis_state.answer_requirements[0]['necessary_deliveries'][0];choices=[row for row in rows if row['kind']==spec['kind'] and delivery['id'] in row['declared_delivery_ids']];assert len(choices)==1
    choice=choices[0];payload={'requirement_revision':loop.context.analysis_state.requirement_revision,'bindings':[{'delivery_id':delivery['id'],'catalogue_ids':[choice['id']]}]}
    result=_answer_targets_invoke(loop,payload,route);snapshot=snapshot_for_turn(loop).as_dict();bound=loop.context.analysis_state.answer_requirements[0]['catalogue_bindings'][delivery['id']]
    (tmp_path/'target-product-kind.json').write_text(json.dumps(dict(route=route,product=product,payload=payload,result=result,choice=choice,snapshot=snapshot,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert result['status']=='host_verified_bindings' and bound==[choice['id']]
    target=snapshot['requirements'][0];assert not target['gap']
    if product=='file_table':assert target['claim_ids']==choice['claim_ids'] and not target['artifact_ids'] and not target.get('effect_ids')
    elif product=='chart':assert target['artifact_ids']==choice['artifact_ids'] and not target.get('effect_ids')
    else:assert target['effect_ids']==choice['effect_ids'] and not target['claim_ids'] and not target['artifact_ids']


@pytest.mark.parametrize('product',['chart','operation'])
def test_normal_target_selects_original_artifact_or_effect_save_refresh_export(engine,tmp_path,monkeypatch,product):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.context import use_agent_context
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response,ToolCall
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    loop,cfg=engine;monkeypatch.setattr(cfg,'project_dir',tmp_path/'project');cfg.project_resolved.mkdir(parents=True,exist_ok=True)
    chart=product=='chart';content='加载附件将其命名为orders；仅生成原图并选择精确产物。' if chart else '仅写原文件并选择精确操作效果。'
    args={'data':'orders','chart_type':'bar','x_col':'day','y_col':'amount','title':'Original selected chart'} if chart else {'path':'original.txt','content':'original bytes'}
    spec={'kind':'chart','scope':{'datasets':['orders']}} if chart else {'kind':'operation','scope':{'operation':{'action':'write_file','arguments':args}}}
    model=_NativeProductModel(content,'orders' if chart else None,'create_chart' if chart else 'write_file',args,[spec]);factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);manager=factory();app=create_app();app.config['agent_manager']=manager
    if chart:
        import pandas as pd
        from tests.support.slice3_publication import _joint_http_answer
        loop,answer=_joint_http_answer(engine,tmp_path,model,['orders'],[pd.DataFrame({'day':['2026-09-01','2026-09-02'],'amount':[10.,20.]})],'target_original_chart')
        assert answer['requirement_outcomes'][0]['status']=='answered' and 'record_answer_targets' not in model.calls
        assert answer['artifact_refs'] and not answer['source_snapshot'].get('effects')
        return
    sid='target_original_operation'
    with app.test_client() as http:
        response=http.post('/api/chat',json={'session_id':sid,'message':content});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+sid).get_json()
    saved=load_session(sid);message=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer(sid,message['answer_ref'])
    with use_agent_context(manager.get(sid).context):export=export_assistant_reply(sid,answer['body'],'md',reply_id=message['reply_id'])
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+sid).get_json()
    (tmp_path/'target-normal-kind.json').write_text(json.dumps(dict(product=product,events=events,answer=answer,refresh=refresh,cold=cold,export=export,calls=model.calls,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert len([v for k,v in events if k=='turn_end'])==1 and next(v for k,v in events if k=='turn_end')['reply_content']==answer['body']
    assert answer['requirement_outcomes'][0]['status']=='answered' and 'record_answer_targets' not in model.calls
    assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (cfg.sessions_resolved/sid/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
    assert bool(answer['artifact_refs'])==chart and bool(answer['source_snapshot'].get('effects'))!=chart
    assert not manager.get(sid).context.analysis_state.analysis_plan and 'start_analysis' not in model.calls


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['comparison_window','correlation_method'])
def test_native_catalogue_exact_window_and_method_filter_preserves_independent_product(engine,tmp_path,route,case):
    from tests.support.publication_runtime import draft
    from data_agent.agent.publication.runtime import collect_products
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    from data_agent.agent.publication.deliveries import catalogue
    loop,cfg=engine
    if case=='comparison_window':
        good=dict(comparison_date_col='day',period_a='2026-09-01~2026-09-06',period_b='2026-09-07~2026-09-12',comparison_output='comparison');bad=dict(good,period_b='2026-10-01~2026-10-06');tool='compare_periods';args=dict(name='orders',date_col='day',metrics='amount',period_a=good['period_a'],period_b=good['period_b']);metrics=['amount']
    else:
        frame=loop.context.workspace.get('orders').copy();frame['x']=range(len(frame));loop.context.workspace.add('orders',frame);good=dict(correlation_method='pearson');bad=dict(correlation_method='spearman');tool='correlation_analysis';args=dict(name='orders',columns='amount,x',method='pearson');metrics=['amount','x']
    specs=[dict(kind='table',scope=dict(datasets=['orders'],metrics=metrics,parameters=p)) for p in [good,bad]];request(loop,'两个明确窗口或相关方法各自交付，不能用第一项代签未执行的第二项。',specs);execute(loop,tool,args);state=loop.context.analysis_state
    claims,artifacts,_,_,effects=collect_products(state,loop.session_id);rows=catalogue(claims,artifacts,effects);deliveries=state.answer_requirements[0]['necessary_deliveries'];valid=next(d for d in deliveries if d['scope']['parameters']==good);invalid=next(d for d in deliveries if d['scope']['parameters']==bad);choice=next(row for row in rows if row['kind']=='table' and all(row['parameters'].get(k)==v for k,v in good.items()) and set(metrics).issubset(row['metrics']))
    root=cfg.sessions_resolved/loop.session_id;before_state=deepcopy(state.to_dict());before_disk=_answer_targets_disk(root);error=None;result=None
    try:result=_answer_targets_invoke(loop,dict(requirement_revision=state.requirement_revision,bindings=[dict(delivery_id=invalid['id'],catalogue_ids=[choice['id']])]),route)
    except ValueError as exc:error=str(exc)
    assert error or result.get('error') or result.get('error_type')
    assert state.to_dict()==before_state and _answer_targets_disk(root)==before_disk
    result=_answer_targets_invoke(loop,dict(requirement_revision=state.requirement_revision,bindings=[dict(delivery_id=valid['id'],catalogue_ids=[choice['id']])]),route);assert result['status']=='host_verified_bindings'
    snap=snapshot_for_turn(loop);body,error=publish(loop,draft(snap));answer=loop._accepted_answer
    assert error is None and answer['requirement_outcomes'][0]['status']!='answered'
    assert set(choice['claim_ids']).issubset(set(answer['source_snapshot']['requirements'][0]['claim_ids']))
    assert all(c['target']['business_product']['parameters'].get(k)==v for c in answer['source_snapshot']['claims'] if c['id'] in choice['claim_ids'] for k,v in good.items())
    (tmp_path/'native-filter-original.json').write_text(json.dumps(dict(route=route,case=case,good=good,bad=bad,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
