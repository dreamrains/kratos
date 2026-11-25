"""Original file, chart, operation, and native answer targets with exact rollback."""

import io
import json
from copy import deepcopy
from pathlib import Path

import pytest

from data_agent.tools.registry import registry

from tests.support.publication_records import _current_record_author, record_disk_snapshot as _answer_targets_disk
from tests.support.publication_runtime import _NativeProductModel, request
from tests.test_trusted_publication_semantics import engine, execute


_answer_targets_out=Path('tmp/s3-answer-targets-20261013-r1')


_answer_targets_routes=['owner'];_answer_targets_modes=['ok','before_save','after_save','after_replace','readback','history_readback','meta_readback','concurrent_append','cancel_after_save','cancel_after_history','reuse_crlf','identity_collision']






@pytest.mark.parametrize('route',_answer_targets_routes)
@pytest.mark.parametrize('mode',_answer_targets_modes)
def test_target_persistence_exact_rollback_s3_answer_targets(engine,tmp_path,monkeypatch,route,mode):
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.session import history
    from data_agent.utils import atomic_files
    from threading import Event, Thread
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
    active_interrupt = [None]
    existing_originals=[]
    pending_append=[]
    attempted, appended = Event(), Event()
    next_message={'role':'user','request_id':'after-original-commit','content':'独立后继输入，不能被原AA事务覆盖。'}
    save_history = history.save_session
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
        if mode == 'cancel_after_save' and not fired:
            fired.append(mode)
            active_interrupt[0].set()
        if mode == 'readback' and not fired:
            fired.append(mode)
            atomic_files.write_text_atomic(path, '{"corrupted":true}')
        if mode == 'concurrent_append' and not fired:
            fired.append(mode)
            def append():
                attempted.set()
                history.push_messages(sid,[next_message])
                appended.set()
            worker=Thread(target=append,daemon=True)
            pending_append.append(worker)
            worker.start()
            assert attempted.wait(5)
            assert not appended.wait(.05), 'Another history writer crossed the active AA commit.'
        return path

    def replace_fault(source_file, destination, **kwargs):
        replace(source_file, destination, **kwargs)
        if mode == 'after_replace' and destination.name == 'analysis_state.json' and not fired:
            fired.append(mode)
            raise OSError('after accepted state replacement')

    def history_fault(*args,**kwargs):
        result=save_history(*args,**kwargs)
        if mode=='cancel_after_history' and not fired:
            fired.append(mode)
            active_interrupt[0].set()
        if mode in {'history_readback','meta_readback'} and not fired:
            fired.append(mode)
            target=root/('conversation.json' if mode=='history_readback' else 'meta.json')
            value=json.loads(target.read_bytes())
            if mode=='history_readback':value[-1]['content']+=' changed-after-save'
            else:value['message_count']=0
            atomic_files.write_text_atomic(target,json.dumps(value,ensure_ascii=False))
        return result

    def observe(session_id, messages, message, state, answer, history_view, metadata, *, interrupt_event):
        assert interrupt_event is manager.get(session_id)._interrupt_event
        active_interrupt[0]=interrupt_event
        if mode in {'reuse_crlf','identity_collision'}:
            # A genuine orphan from this same actual candidate can be reused
            # after recovery, but it cannot be replaced under one answer ID.
            value=deepcopy(answer)
            if mode=='identity_collision':
                value['body']+=' An independently changed original.'
                fired.append(mode)
            path=root/'analyses'/('answer_'+answer['answer_id'][-24:]+'.json')
            raw=json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8').replace(b'\n',b'\r\n')
            path.write_bytes(raw)
            existing_originals.append((path,raw))
        before, before_disk = deepcopy(state.to_dict()), disk()
        try:
            with monkeypatch.context() as fault:
                fault.setattr(AnalysisSessionState, 'save', save_fault)
                fault.setattr(atomic_files, 'replace_file', replace_fault)
                fault.setattr(history, 'save_session', history_fault)
                return commit(session_id, messages, message, state, answer, history_view, metadata,interrupt_event=interrupt_event)
        finally:
            for worker in pending_append:
                worker.join(5)
                assert not worker.is_alive() and appended.is_set()
            observations.append((before, before_disk, deepcopy(state.to_dict()), disk(), answer))

    monkeypatch.setattr(history, 'commit_accepted_answer', observe)
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO(source), 'orders.csv')})
        assert upload.status_code == 200
        model.tickets = {'orders': upload.get_json()}
        reviewer.review_originals.add(prompt)
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompt,
                                                      'uploads': list(model.tickets.values())}))
        if mode in {'ok','reuse_crlf','concurrent_append'}:
            _, reply, saved = _answer(http, manager, sid, events)
    (before, before_disk, after, after_disk, answer), = observations
    accepted = {part['ref'] for part in answer['render_trace']
                if part['kind'] == 'claim' and part['disposition'] == 'accepted'}
    assert {c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in accepted} == {15, 180}
    assert before['answer_requirements'] == after['answer_requirements']
    if mode in {'ok','reuse_crlf','concurrent_append'}:
        assert fired == (['concurrent_append'] if mode=='concurrent_append' else [])
        assert answer == saved and len(after['accepted_answers']) == len(before['accepted_answers']) + 1
        assert all(row['status'] == 'answered' for row in saved['requirement_outcomes'])
        if mode=='concurrent_append':
            canonical=history.load_canonical_history(sid).messages
            published,=[row for row in canonical if row.get('answer_id')==saved['answer_id']]
            assert published['content']==saved['body'] and canonical[-1]==next_message
        _cold_refresh_export(cfg, sid, reply, saved)
    else:
        assert fired == [mode] and before == after and before_disk == after_disk
        assert not any(row.get('answer_ref') for row in history.load_session(sid)['messages'])
        if mode.startswith('cancel_'):
            assert any(name=='turn_end' and data.get('status')=='cancelled' for name,data in events),events
        else:assert any(name == 'error' for name, _ in events)
    assert all(path.read_bytes()==raw for path,raw in existing_originals)
    (tmp_path / 'target-persistence.json').write_text(json.dumps({
        'original': original, 'prompt': prompt, 'candidate': answer, 'before': before, 'after': after,
        'before_disk': before_disk, 'after_disk': after_disk, 'events': events, 'fired': fired,
    }, ensure_ascii=False), encoding='utf8')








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
    chart=product=='chart';content='加载附件将其命名为orders；比较2026-09-01和2026-09-02的amount，再生成原图并选择精确产物。' if chart else '只导出本会话并选择精确导出效果。'
    args={'data':'orders','chart_type':'bar','x_col':'day','y_col':'amount','title':'Original selected chart','purpose':'evidence','scale_mode':'raw'} if chart else {'title':'original','format':'markdown'}
    spec={'kind':'chart','scope':{'datasets':['orders']}} if chart else {'kind':'operation','scope':{'operation':{'action':'export_conversation','arguments':args}}}
    model=_NativeProductModel(content,'orders' if chart else None,'create_chart' if chart else 'export_conversation',args,[spec]);factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);manager=factory();app=create_app();app.config['agent_manager']=manager
    if chart:
        import pandas as pd
        import plotly.graph_objects as go
        monkeypatch.setattr(go.Figure,'to_image',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('no static renderer')))
        model.actions.insert(-1,('compare_periods',{'name':'orders','date_col':'day','metrics':'amount',
            'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}))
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
    assert answer['requirement_outcomes'][0]['status']=='not_computed' and 'record_answer_targets' not in model.calls
    assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (cfg.sessions_resolved/sid/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
    from data_agent.agent.operation_effects import resolve_operation_effect
    effects=[effect for row in manager.get(sid).context.analysis_state.tool_receipts if row['tool_name']=='export_conversation' and (effect:=resolve_operation_effect(session_id=sid,receipt_id=row['id']))]
    assert not answer['artifact_refs'] and not answer['source_snapshot']['effects'] and len(effects)==1
    assert (cfg.sessions_resolved.parent/effects[0]['object']['name']).is_file()
    assert 'analysis_plan' not in manager.get(sid).context.analysis_state.to_dict() and 'start_analysis' not in model.calls


@pytest.mark.parametrize('case',['comparison_window','correlation_method'])
def test_native_catalogue_exact_window_and_method_filter_preserves_independent_product(engine,tmp_path,case):
    from tests.support.slice3_publication import _joint_http_answer
    from data_agent.agent.publication.deliveries import catalogue,matches
    from tests.support.native_method_cases import _correlation_oracle

    loop,_=engine
    frame=loop.context.workspace.get('orders').copy()
    prefix='两个明确窗口或相关方法各自交付，不能用第一项代签未执行的第二项。'
    if case=='comparison_window':
        good=dict(comparison_date_col='day',period_a='2026-09-01~2026-09-06',period_b='2026-09-07~2026-09-12',comparison_output='comparison')
        bad=dict(good,period_b='2026-10-01~2026-10-06')
        tool='compare_periods'
        args=dict(name='orders',date_col='day',metrics=['amount'],period_a=good['period_a'],period_b=good['period_b'])
        metrics=['amount']
        quotes=['比较orders在2026-09-01~2026-09-06与2026-09-07~2026-09-12的amount金额变化。',
                '另比较orders在2026-09-01~2026-09-06与2026-10-01~2026-10-06的amount金额变化。']
    else:
        frame['x']=range(len(frame))
        good=dict(correlation_method='pearson');bad=dict(correlation_method='spearman')
        tool='correlation_analysis';args=dict(name='orders',columns='amount,x',method='pearson');metrics=['amount','x']
        quotes=['给出orders的amount与x的pearson相关矩阵。','另给出orders的amount与x的spearman相关矩阵。']
    content=prefix+'加载附件，将其命名为orders。'+''.join(quotes)
    specs=[dict(kind='table',scope=dict(datasets=['orders'],metrics=metrics,parameters=p)) for p in [good,bad]]
    model=_NativeProductModel(content,'orders',tool,args,specs,
        preparatory_calls=[('start_analysis',{'datasets':['orders'],'obligations':[
            {'kind':'table','scope':deepcopy(spec['scope']),
             'source_ref':{'message_ref':'$original_message','start':content.index(q),'end':content.index(q)+len(q)}}
             for q,spec in zip(quotes,specs)]})],
        expected_result_available=False,terminal_content=[],batch_actions=False)
    sdk=[]
    loop,answer=_joint_http_answer(engine,tmp_path,model,['orders'],[frame],'native_filter_'+case,sdk_requests=sdk)
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']==tool]
    assert len(receipts)==1 and receipts[0]['arguments']['name']=='orders'
    if case=='comparison_window':
        assert all(receipts[0]['arguments'][k]==good[k] for k in ('period_a','period_b'))
    else:
        assert receipts[0]['arguments']['method']=='pearson'
    accepted={r['ref'] for r in answer['render_trace'] if r['kind']=='claim' and r['disposition']=='accepted'}
    rows=catalogue(answer['source_snapshot']['claims'],answer['source_snapshot']['artifacts'],answer['source_snapshot']['effects'])
    identities=answer['source_snapshot']['data_identities']
    eligible=[r for r in rows if matches(dict(id='good',**specs[0]),r,identities,explicit=True)]
    assert eligible and any(set(r['claim_ids'])&accepted for r in eligible)
    assert not any(matches(dict(id='bad',**specs[1]),r,identities,explicit=True) for r in rows)
    assert not any(o['status']=='answered' for o in answer['requirement_outcomes'])
    claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in accepted]
    if case=='comparison_window':
        values=[c['value']['amount']['exact_aggregates'] for c in claims
                if isinstance(c['value'],dict) and 'amount' in c['value'] and 'exact_aggregates' in c['value']['amount']]
        import pandas as pd
        a=sum(float(v) for d,v in zip(frame['day'],frame['amount']) if pd.Timestamp('2026-09-01')<=pd.Timestamp(d)<=pd.Timestamp('2026-09-06'))
        b=sum(float(v) for d,v in zip(frame['day'],frame['amount']) if pd.Timestamp('2026-09-07')<=pd.Timestamp(d)<=pd.Timestamp('2026-09-12'))
        assert values==[dict(period_a=a,period_b=b,diff=b-a)]
    else:
        expected=_correlation_oracle(frame['amount'],frame['x'],'pearson')
        matrices=[c['value'] for c in claims if c['target'].get('business_product',{}).get('parameters',{}).get('correlation_method')=='pearson']
        assert any(isinstance(m,dict) and m.get('amount',{}).get('x')==expected for m in matrices)
    assert any(r['purpose']=='publication_review' for r in sdk)
    (tmp_path/'native-filter-original.json').write_text(json.dumps(dict(case=case,good=good,bad=bad,original=prefix,
        request=content,receipts=receipts,answer=answer,sdk=sdk,Provider=0),ensure_ascii=False,indent=2),'utf-8')


@pytest.mark.parametrize('punctuation',['，','。'])
@pytest.mark.parametrize('limit',['只统计2026-09-01','继续剔除退款订单','沿用上轮筛选口径'])
def test_uploaded_open_method_keeps_original_limit_before_c14(engine,tmp_path,punctuation,limit):
    from tests.support.slice3_publication import _joint_http_answer
    loop,_=engine
    frame=loop.context.workspace.get('orders').copy();frame['x']=range(len(frame))
    quote='给出orders的amount与x的pearson相关矩阵'
    content='加载附件，将其命名为orders。'+quote+punctuation+limit+'。'
    from tests.support.execution_authorization import is_authorization_request, authorization_response
    class PendingScope(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content'])
                self.authorization_requests.append(deepcopy(request))
                assert request['current_request']['text']==content
                # The independent scope oracle permits the original input and
                # registration, but leaves the unresolved calculation ungranted.
                return authorization_response(request,permitted=('load_data','start_analysis'))
            return super().chat(messages,system=system,tools=tools,**kwargs)
    duty={'kind':'table','scope':{'datasets':['orders'],'metrics':['amount','x'],
        'parameters':{'correlation_method':'pearson'}},
        'source_ref':{'message_ref':'$original_message','start':content.index(quote),'end':content.index(quote)+len(quote)}}
    model=PendingScope(content,'orders','correlation_analysis',
        {'name':'orders','columns':'amount,x','method':'pearson'},[],
        preparatory_calls=[('start_analysis',{'datasets':['orders'],'obligations':[duty]})],
        review_proposals=[duty],expected_result_available=False,batch_actions=False,terminal_content=[])
    sdk=[]
    loop,answer=_joint_http_answer(engine,tmp_path,model,['orders'],[frame],'open_method_date',sdk_requests=sdk)
    assert not any(r['tool_name']=='correlation_analysis' for r in loop.context.analysis_state.tool_receipts)
    assert sum(r['purpose']=='execution_authorization' for r in sdk)==1
    assert not any(o['status']=='answered' for o in answer['requirement_outcomes'])
    original,=model.authorization_requests
    assert original['current_request']['text']==content and limit in original['current_request']['text']
    root=next(r for r in loop.context.analysis_state.answer_requirements
        if r.get('request_root') and r['original_text']==content)
    assert root['original_text']==content
    denied=[m for m in loop.messages if m.get('name')=='correlation_analysis']
    assert denied and all(m.get('tool_issue',{}).get('code')=='execution_not_authorized' for m in denied)


@pytest.mark.parametrize('suffix',['排除退款订单','并剔除退款订单','不含退款订单'])
def test_open_method_keeps_unresolved_scope_in_the_actual_c14_request(engine,tmp_path,suffix):
    from tests.support.slice3_publication import _joint_http_answer
    from tests.support.execution_authorization import is_authorization_request,authorization_response
    loop,_=engine
    frame=loop.context.workspace.get('orders').copy();frame['x']=range(len(frame))
    quote='给出orders的amount与x的pearson相关矩阵'
    content='加载附件将其命名为orders。'+quote+'，'+suffix+'。'
    duty={'kind':'table','scope':{'datasets':['orders'],'metrics':['amount','x'],
        'parameters':{'correlation_method':'pearson'}},
        'source_ref':{'message_ref':'$original_message','start':content.index(quote),'end':content.index(quote)+len(quote)}}
    class ScopeReview(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content']);self.authorization_requests.append(request)
                assert request['current_request']['text']==content
                action,=request['proposed_actions'].values()
                assert action['name']=='load_data' and action['action']['arguments']['name']=='orders'
                assert action['action']['arguments']['source'].startswith('upload:')
                # Preserve the original input; no actual filtered predecessor
                # satisfies the unresolved later calculation.
                return authorization_response(request,permitted=('load_data','start_analysis'))
            return super().chat(messages,system=system,tools=tools,**kwargs)
    args={'name':'orders','columns':'amount,x','method':'pearson'}
    model=_NativeProductModel(content,'orders','correlation_analysis',args,[],
        preparatory_calls=[('start_analysis',{'datasets':['orders'],'obligations':[duty]})],
        expected_result_available=False,batch_actions=False,terminal_content=[])
    review=ScopeReview('',None,None,None,[],review_proposals=[duty],expected_result_available=False)
    sdk=[]
    loop,answer=_joint_http_answer(engine,tmp_path,model,['orders'],[frame],'open_scope_c14',
        auxiliary_client=review,sdk_requests=sdk)
    assert len(review.authorization_requests)==1
    assert not any(r['tool_name']=='correlation_analysis' for r in loop.context.analysis_state.tool_receipts)
    assert not any(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert sum(r['purpose']=='execution_authorization' for r in sdk)==1
