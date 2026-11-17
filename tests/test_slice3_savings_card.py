"""Original savings-card payment, denominator, time-window, and accounting cases."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from data_agent.tools.registry import registry

from tests.support.publication_runtime import _NativeProductModel as _NativeOriginalModel
from tests.support.publication_runtime import public_request_original, is_publication_review
from tests.support.slice3_original_inputs import _f1_card_case, _native_accounting_actions
from tests.support.slice3_publication import _joint_http_answer
from tests.test_trusted_publication_semantics import engine, execute


# F1 original conditions share the existing sandbox and confirmation kernel.
def _f1_frames():
    cards=pd.DataFrame({'user_id':['u1','u2','u3'],'card_amount':[10,10,10],
                        'expires_at':['2026-09-15','2026-09-30','2026-10-15']})
    payments=pd.DataFrame([
        ('p1','u1','2026-09-01','purchase',10),('p2','u1','2026-09-30','purchase',20),
        ('p3','u1','2026-10-01','purchase',30),('p4','u2','2026-09-15','purchase',10),
        ('p5','u2','2026-10-15','purchase',20),('p6','u3','2026-09-30','purchase',10),
        ('p7','u3','2026-10-02','purchase',20),('p8','u4','2026-09-01','purchase',5),
        ('p9','u4','2026-09-02','purchase',5),('r1','u1','2026-09-16','renewal',10),
        ('r2','u2','2026-10-01','renewal',10),('r3','u3','2026-09-20','renewal',10)],
        columns=['order_id','user_id','date','event_kind','amount'])
    return cards,payments


def _f1_parameters(mode='buyers',days=30):
    return {'start_date':'2026-09-01','end_date':'2026-09-'+('30' if days==30 else '07'),
            'window_days':days,'filters':{'denominator':mode,'user_col':'user_id',
            'event_date_col':'date','event_kind_col':'event_kind','expiry_col':'expires_at',
            'renewal_rule':'expiry_in_window;renewal_at_or_after_expiry_and_before_observation_end'}}


def _declared_program_outputs(specs, *, omit=()):
    """Authored fixture outputs, never inferred from code or model prose."""
    result=[]
    for spec in specs:
        assert spec['kind'] in {'measurement','table','series','fit','forecast','scenario'}
        for key in spec['scope'].get('metrics',[]):
            if key not in omit and not any(row['key']==key for row in result):
                result.append({'key':key,'kind':spec['kind']})
    assert result
    return result


def _f1_rate_code(mode='buyers',days=30):
    end='2026-09-'+('30' if days==30 else '07')
    return """cards=get_dataset('f1_cards')
payments=get_dataset('f1_payments')
start=pd.Timestamp('2026-09-01')
end=pd.Timestamp(%r)
dates=pd.to_datetime(payments['date'])
window=payments[(dates>=start)&(dates<end+pd.Timedelta(days=1))].copy()
purchases=window[window['event_kind']=='purchase']
mode=%r
if mode=='renewal':
    expiry=pd.to_datetime(cards['expires_at'])
    eligible=cards[(expiry>=start)&(expiry<=end)].copy()
    joined=window[window['event_kind']=='renewal'].merge(eligible,on='user_id')
    valid=joined[pd.to_datetime(joined['date'])>=pd.to_datetime(joined['expires_at'])]
    denominator=int(eligible['user_id'].nunique())
    numerator=int(valid['user_id'].nunique())
else:
    eligible=cards['user_id'] if mode=='buyers' else purchases['user_id']
    counts=purchases[purchases['user_id'].isin(eligible)].groupby('user_id').size()
    denominator=int(eligible.nunique())
    numerator=int((counts>=2).sum())
result={'复购率' if mode!='renewal' else '到期续购率':float(numerator)/denominator if denominator else None,
        '口径明细':{'分子':numerator,'分母':denominator,'分母定义':mode,'窗口开始':'2026-09-01','窗口结束':%r}}
""" % (end,mode,end)


def _f1_specs(mode='buyers',days=30):
    scope={'datasets':['f1_cards','f1_payments'],'parameters':_f1_parameters(mode,days)}
    return [{'kind':'measurement','scope':dict(scope,metrics=['到期续购率' if mode=='renewal' else '复购率'],quantity='value')},
            {'kind':'table','scope':dict(scope,metrics=['口径明细'])}]


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('case',['buyers30','buyers7','payers30','renewal30','wrong_window','wrong_denominator','tampered_parameter'])
def test_f1_original_denominator_window_due_and_mismatched_declaration_cross_interfaces(engine,tmp_path,route,case):
    from data_agent.tools.sandbox import run_python
    from tests.test_trusted_publication_runtime import request,draft
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;cards,payments=_f1_frames();loop.context.workspace.add('f1_cards',cards);loop.context.workspace.add('f1_payments',payments)
    mode='renewal' if case=='renewal30' else 'payers' if case=='payers30' else 'buyers';days=7 if case=='buyers7' else 30
    request(loop,'仅按明确分母和2026-09-01开始的含首尾窗口计算描述性复购；到期续购按窗口内已到期用户且到期当日以后续费定义，不推断因果。',_f1_specs(mode,days))
    args={'code':_f1_rate_code(mode,days),'inputs':['f1_cards','f1_payments'],
        'outputs':_declared_program_outputs(_f1_specs(mode,days)),'business_parameters':_f1_parameters(mode,days)}
    if case=='wrong_window':args['business_parameters']=_f1_parameters(mode,7)
    if case=='wrong_denominator':args['business_parameters']=_f1_parameters('payers',days)
    if route=='automatic':
        rid,result=execute(loop,'run_python',args)
    else:
        binding=loop._capture_tool_execution_binding('run_python',args);plan=loop.context.analysis_state.analysis_plan;step=plan['method_plan'][0]
        binding.update(plan_id=plan['id'],plan_sha256=plan['plan_sha256'],step_id=step['step_id'],requirement_ids=step['requirement_ids'],required_delivery_ids=[d['id'] for d in step['required_deliveries']])
        call=run_python(**args) if route=='direct' else registry.execute('run_python',args)
        result=json.loads(call) if isinstance(call,str) else call.data or json.loads(call.summary)
        rid=loop._record_turn_tool_result('run_python',call if isinstance(call,str) else call.summary,args,'f1_actual',result,execution_binding=binding)
    if case=='tampered_parameter':result['business_parameters']=_f1_parameters('payers',7);_tamper(loop,cfg,rid,result)
    snapshot=snapshot_for_turn(loop);host=snapshot.as_dict();body,error=publish(loop,draft(snapshot))
    (tmp_path/'f1-cross-interface.json').write_text(json.dumps({'route':route,'case':case,'arguments':args,'result':result,'host':host,'body':body,'error':error,'Provider':0,'remote_MCP':0,'level':'kernel;not normal AgentLoop'},ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='tampered_parameter':assert not host['requirements'][0]['claim_ids'] and host['requirements'][0]['gap'];return
    data=result['result_data'];metric='到期续购率' if mode=='renewal' else '复购率'
    oracle_case='buyers30' if case.startswith('wrong_') else case
    expected={'buyers30':1/3,'buyers7':0.,'payers30':.5,'renewal30':.5}[oracle_case]
    assert data[metric]==pytest.approx(expected)
    assert (data['口径明细']['分子'],data['口径明细']['分母'])=={'buyers30':(1,3),'buyers7':(0,3),'payers30':(2,4),'renewal30':(1,2)}[oracle_case]
    assert set(result['dataset_reads'])=={'f1_cards','f1_payments'}
    assert any(r['gap'] is not None for r in host['requirements'] if not r['withdrawn'])
    assert all(c['target'].get('completion_gap') for c in host['claims'] if c['basis_refs'][0]['tool_name']=='run_python')
    assert any(row['status']!='answered' for row in loop._accepted_answer['requirement_outcomes'])
    assert data['口径明细']['分母定义']==mode and data['口径明细']['窗口结束']==_f1_parameters(mode,days)['end_date']


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('change',['same','unrelated','related','renewal','window7'])
def test_f1_original_business_choice_reuse_respects_expiry_goal_window_and_real_reload(engine,tmp_path,route,change):
    from data_agent.agent.loop import SuspendedForConfirmation
    from data_agent.agent.loop import UserConfirmationRequired
    from data_agent.tools.interaction import ask_user_question
    from tests.test_trusted_publication_runtime import request
    loop,_=engine;cards,payments=_f1_frames();loop.context.workspace.add('f1_cards',cards);loop.context.workspace.add('f1_payments',payments)
    specs=_f1_specs()
    for item in specs:item['scope']['parameters'].pop('filters',None)
    request(loop,'复购分母尚未定义，30天窗口为9月1日至30日；请选择全部购卡用户或窗口付费用户。',specs)
    payload={'question':'复购分母采用全部购卡用户还是窗口付费用户？','confirmation_type':'metric_scope','blocking_reason':'两种真实分母分别为3与4，会改变结果。','options':[{'label':'全部购卡用户','value':'buyers'},{'label':'窗口付费用户','value':'payers'}]}
    def invoke():
        if route=='automatic':return loop._suspend_for_required_question_payload(payload,source='question_need_detector',operation='metric_scope')
        try:ask_user_question(**payload) if route=='direct' else registry.execute('ask_user_question',payload)
        except UserConfirmationRequired as signal:return loop._suspend_for_confirmation_request(signal,turn_id=loop._publication_turn_id)
        raise AssertionError('actual question signal missing')
    first=invoke();assert isinstance(first,SuspendedForConfirmation);service=loop._confirmation_runtime();active=service.checkpoint(loop.session_id)
    resolved=service.respond(loop.session_id,active.confirmation_id,'buyers',active.version,'f1_denominator_once');before=resolved.to_dict()
    assert resolved.resolution_params['host_binding']['status']=='host_bound'
    if change=='unrelated':loop.context.workspace.add('unrelated',pd.DataFrame({'id':[999]}))
    elif change=='related':loop.context.workspace.add('f1_payments',payments.iloc[:-1].copy())
    elif change in {'renewal','window7'}:request(loop,'改为到期续购，新分母尚未定义。' if change=='renewal' else '改为7天窗口，复购分母仍待选择。',_f1_specs('renewal' if change=='renewal' else 'buyers',7 if change=='window7' else 30))
    loop._publication_turn_id='f1_next_request';result=invoke()
    records=service._store(loop.session_id).load_records()
    (tmp_path/'f1-reuse.json').write_text(json.dumps({'route':route,'change':change,'original':before,'records':{k:r.to_dict() for k,r in records.items()},'result':vars(result) if hasattr(result,'__dict__') else result,'Provider':0},ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    assert service.get(loop.session_id,active.confirmation_id).to_dict()==before
    if change in {'same','unrelated'}:assert result is None if route=='automatic' else isinstance(result,str)
    else:assert isinstance(result,SuspendedForConfirmation) and result.confirmation_id!=active.confirmation_id


def _f1_native_rate_actions(mode, days, prefix, payment_source='f1_payments', all_cards=False):
    """Authored original F1 method using the existing native transformation contracts."""
    start='2026-09-01';end='2026-09-'+('30' if days==30 else '07')
    event='renewal' if mode=='renewal' else 'purchase'
    selected=prefix+'_events';grouped=prefix+'_users';joined=prefix+'_eligible'
    actions=[('transform_data',dict(name=payment_source,operation='filter',save_as=selected,
        condition=f"event_kind == '{event}' and date >= '{start}' and date <= '{end}'"))]
    if mode=='renewal':
        eligible='f1_cards'
        if not all_cards:
            eligible=prefix+'_due'
            actions.append(('transform_data',dict(name='f1_cards',operation='filter',save_as=eligible,
                condition=f"expires_at >= '{start}' and expires_at <= '{end}'")))
        actions.extend([
            ('transform_data',dict(name=eligible,operation='merge',other_name=selected,merge_on='user_id',merge_how='left',save_as=joined)),
            ('derive_field',dict(name=joined,field_name='renewed',expression='1 * (date >= expires_at)')),
            ('transform_data',dict(name=joined+'_renewed',operation='group_aggregate',group_by=['user_id'],
                aggregations=[dict(column='renewed',functions=['max'])],save_as=grouped))])
        source=grouped;expression='renewed_max'
    else:
        actions.append(('transform_data',dict(name=selected,operation='group_aggregate',group_by=['user_id'],
            aggregations=[dict(column='order_id',functions=['size'])],save_as=grouped)))
        source=grouped
        if mode=='buyers':
            buyers=prefix+'_buyers'
            actions.extend([('transform_data',dict(name='f1_cards',operation='group_aggregate',group_by=['user_id'],
                aggregations=[dict(column='card_amount',functions=['max'])],save_as=buyers)),
                ('transform_data',dict(name=buyers,operation='merge',other_name=grouped,
                merge_on='user_id',merge_how='left',save_as=joined))])
            source=joined
        expression='1 * (order_id_size >= 2)'
    actions.append(('derive_field',dict(name=source,field_name='repeat_flag',expression=expression)))
    final=source+'_repeat_flag'
    actions.extend([('derive_field',dict(name=final,field_name='all_group',expression='1')),
        ('transform_data',dict(name=final+'_all_group',operation='group_aggregate',group_by=['all_group'],
            aggregations=[dict(column='repeat_flag',functions=['sum','size','mean'])],save_as=prefix+'_result')),
        ('preview_data',dict(name=prefix+'_result',n=1))])
    for name,args in actions:assert not registry.get(name).argument_errors(args),(name,args)
    return actions,final


def _f1_original_rate_scope(selection, days=30):
    """Test-author business intent, independent of the chosen tool products."""
    end='2026-09-'+('30' if days==30 else '07')
    renewal=selection in {'expired','all_cards'}
    denominator={
        'buyers':'all_card_users', 'payers':'window_paying_users',
        'expired':'card_users_expiring_in_window', 'all_cards':'all_card_users',
    }[selection]
    return {'datasets':['f1_cards','f1_payments'],
        'metrics':['到期续购率','续购人数','分母人数'] if renewal else ['复购率','复购人数','分母人数'],
        'parameters':{'start_date':'2026-09-01','end_date':end,'window_days':days,
            'filters':{'denominator':denominator,'user_col':'user_id','event_date_col':'date',
                'event_kind':'renewal' if renewal else 'purchase',
                'numerator':'renewal_at_or_after_expiry_and_before_observation_end' if renewal
                    else 'users_with_at_least_two_purchase_records_in_window',
                'expiry_col':'expires_at' if renewal else 'not_used',
                'scope_limit':'descriptive_observation_only_not_causal'}}}


class _F1NativeRateModel:
    """Normal F1 uses real native effects and measurements, with one public review."""
    def __init__(self,content,mode,days,question=None):
        self.delegate=_NativeOriginalModel(content,'','describe_dataset',{},[],business_datasets=['f1_cards','f1_payments'])
        self.mode,self.days,self.question=mode,days,question
        self.tickets={};self.asked=False;self.replacing=False;self.relations={};self.received_answers=[];self.renewal_choice=False
        self.marker=None;self.phase=0;self.response_seen=set();self.payment_source='f1_payments';self.all_cards=False
        self.scope_replacement=None
    @property
    def calls(self):return self.delegate.calls
    def _scope_proposal(self):
        choices=[]
        options=(('expired','窗口内已到期用户'),('all_cards','全部购卡用户')) if self.renewal_choice else (
            ('buyers','全部购卡用户'),('payers','窗口付费用户'))
        for value,label in options:
            result={'source_ref':'$original_message',
                'meaning':('到期续购率' if self.renewal_choice else '描述性复购率')+'及其分子分母；分母采用'+label,
                'scope':_f1_original_rate_scope(value,self.days)}
            if self.scope_replacement is not None:result['replaces']=self.scope_replacement
            choices.append({'value':value,'label':label,'results':[result],
                'explicit_limit_refs':['$original_message']})
        return {'choices':choices}
    def _actions(self, *, include_business_transaction=True):
        actions,final=_f1_native_rate_actions(self.mode,self.days,'f1_native_'+str(self.phase),self.payment_source,self.all_cards)
        transactions=[]
        if include_business_transaction and self.replacing and self.tickets:
            self.payment_source='f1_payments_v2'
            ticket=next(iter(self.tickets.values()))
            transactions=[('load_data',{'source':ticket['filename'],'name':self.payment_source}),
                ('replace_current_analysis_source',{'data':'f1_payments','replacement':self.payment_source})]
            actions,final=_f1_native_rate_actions(self.mode,self.days,'f1_native_'+str(self.phase),self.payment_source,self.all_cards)
        elif include_business_transaction:
            transactions=[('continue_analysis',{})] if self.replacing else [
                ('start_analysis',{'datasets':['f1_cards','f1_payments']})]
        if self.question and not self.asked:
            # Load and select the original business before the original card.
            # Only the author's full business alternatives receive public refs;
            # no scope is inferred from the question, tool list or result table.
            transactions.append(('ask_user_question',{
                'question':self.question['question'],
                'necessary_scope':json.dumps(self._scope_proposal(),ensure_ascii=False)}))
        self.delegate.args={'name':final,'record_count':True,'sum_columns':['repeat_flag']}
        self.delegate.actions=transactions+actions
        self.delegate.bind_new_business=False
        self.delegate.business_started=False
    def chat(self,messages,system='',**kw):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from tests.support.execution_authorization import is_authorization_request
        if is_authorization_request(kw.get('tools')):
            return self.delegate.chat(messages,system=system,**kw)
        from data_agent.llm.client import Response,ToolCall
        if is_publication_review(system):return self.delegate.chat(messages,system=system,**kw)
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
        source=view['request_source']
        marker=public_request_original(view)
        if marker!=self.marker:
            self.marker=marker;self.phase+=1;self._actions()
        self.delegate.tickets={} if self.replacing else self.tickets
        if self.question:
            public=[m['content'] for m in messages if m.get('role')=='user' and m.get('content','').startswith('<confirmation_response') and 'User answered: ' in m['content']]
            if public and public[-1] not in self.response_seen:
                self.response_seen.add(public[-1]);choice=public[-1].partition('User answered: ')[2].splitlines()[0]
                self.received_answers.append(choice)
                if self.renewal_choice:
                    assert choice in {'expired','all_cards'};self.mode='renewal';self.all_cards=choice=='all_cards'
                else:assert choice in {'buyers','payers'};self.mode=choice
                self._actions(include_business_transaction=False)
        response=self.delegate.chat(messages,system=system,**kw)
        if any(call.name=='ask_user_question' for call in response.tool_calls or []):self.asked=True
        return response
    def stream_chat_structured(self,*a,**kw):
        from data_agent.llm.client import StreamTextDelta,StreamComplete
        response=self.chat(*a,**kw)
        if response.text:yield StreamTextDelta(response.text)
        yield StreamComplete(response)


@pytest.mark.parametrize('case',['known30','known7','due','choose_buyers','choose_payers'])
def test_f1_normal_original_denominator_window_and_due_choice_actual_upload_save_refresh_export(engine,tmp_path,case):
    import io,hashlib,time
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;cards,payments=_f1_frames();mode='renewal' if case=='due' else 'buyers';days=7 if case=='known7' else 30
    names=['f1_cards','f1_payments'];content='加载两份输入，将其命名为f1_cards和将其命名为f1_payments；仅计算'+('到期续购率，分母为9月内已到期购卡用户，分子为到期当日及以后、截至9月30日有renewal记录的这些用户。' if case=='due' else '描述性复购率，分子为窗口内至少两条purchase记录的用户，'+('分母尚未选择，请在全部购卡用户和窗口付费用户间提问。' if case.startswith('choose') else '分母为全部购卡用户。'))+'窗口为2026-09-01至2026-09-'+('07，7天' if days==7 else '30，30天')+'含首尾，保留分子分母及口径，不推断因果。'
    question={'question':'复购分母采用全部购卡用户还是窗口付费用户？','confirmation_type':'metric_scope','blocking_reason':'真实分母3或4会改变复购率。','options':[{'label':'全部购卡用户','value':'buyers'},{'label':'窗口付费用户','value':'payers'}]} if case.startswith('choose') else None
    model=_F1NativeRateModel(content,mode,days,question);factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);manager=factory();app=create_app();app.config['agent_manager']=manager;sid='f1_original_'+case;phases=[]
    def events(response):return [(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    def timed_events(phase, call):
        began=time.perf_counter();wall=time.time();rows=[];returned=False
        try:
            rows=events(call());returned=True
            return rows
        finally:
            observation={'case':case,'phase':phase,'started_unix':wall,
                'elapsed_seconds':time.perf_counter()-began,'returned':returned,
                'terminal_statuses':[value.get('status') for kind,value in rows if kind=='turn_end'],
                'measurement':'Provider-disabled original local HTTP chain; timing does not sign oracle/semantic acceptance',
                'actual_provider_usage':None}
            with (tmp_path/'f1-http-phase-timings.jsonl').open('a',encoding='utf-8') as handle:
                handle.write(json.dumps(observation,ensure_ascii=False)+'\n')
    def check(http,ev,expected,detail):
        saved=load_session(sid);message=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer(sid,message['answer_ref']);refresh=http.get('/api/sessions/'+sid).get_json();ends=[v for k,v in ev if k=='turn_end']
        selected={p['ref'] for p in answer['render_trace'] if p['kind']=='claim' and p['disposition']=='accepted'}
        current_loop=manager.get(sid);state=current_loop.context.analysis_state
        original=next(m['request_id'] for m in reversed(current_loop.messages) if m.get('role')=='user' and m.get('request_id'))
        request_id=next(r['id'] for r in state.answer_requirements if r.get('request_root') and r.get('source_message_ref')==original)
        receipts={r['id'] for r in state.tool_receipts if r.get('request_requirement_id')==request_id}
        claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in selected
            and any(b['receipt_id'] in receipts for b in c['basis_refs'])]
        rate=next(c for c in claims if c['basis_refs'][0]['tool_name']=='preview_data' and c['basis_refs'][0]['result_path']==['data'])
        values=rate['value'];assert len(values)==1
        assert len(ends)==1 and ends[0]['status']=='completed' and all(r['status'] in {'answered','withdrawn'} for r in answer['requirement_outcomes'])
        assert values[0]['repeat_flag_mean']==pytest.approx(expected) and (values[0]['repeat_flag_sum'],values[0]['repeat_flag_size'])==detail
        assert answer['body']==message['content']==ends[0]['reply_content']
        receipts=manager.get(sid).context.analysis_state.tool_receipts
        filters=[r['arguments']['condition'] for r in receipts if r['tool_name']=='transform_data' and r['arguments']['operation']=='filter']
        assert any("date >= '2026-09-01'" in f and ("date <= '2026-09-30'" if days==30 else "date <= '2026-09-07'") in f for f in filters)
        assert not any(r['tool_name']=='run_python' for r in receipts)
        assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==answer['body'] for m in refresh['messages'])
        with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer['body'],'md',reply_id=message['reply_id'])
        assert exported['status']=='exported' and answer['body'] in (cfg.sessions_resolved/sid/'reports'/exported['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
        phases.append({'events':ev,'answer':answer,'saved':saved,'refresh':refresh,'export':exported,'calls':list(model.calls)})
        return message,answer,rate
    with app.test_client() as http:
        for name,frame in zip(names,[cards,payments]):
            raw=frame.to_csv(index=False).encode('utf-8');ticket=http.post('/api/upload',data={'file':(io.BytesIO(raw),name+'.csv')},content_type='multipart/form-data').get_json();assert ticket['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest();model.tickets[name]=ticket
        first=timed_events('initial',lambda:http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':list(model.tickets.values())}));(tmp_path/'f1-normal-initial.json').write_text(json.dumps({'case':case,'events':first,'saved':load_session(sid)},ensure_ascii=False,indent=2),encoding='utf-8');final=first
        if question:
            active=http.get('/api/sessions/'+sid).get_json()['active_confirmation']
            # The original choice is now the complete necessary-range card,
            # rather than an unbound bare metric question. Its real original
            # request, both business alternatives and exact values stay visible.
            assert active and content in active['question']
            assert {option['value'] for option in active['options']}=={'buyers','payers','revise_scope'}
            assert {option['value']:option['label'] for option in active['options'] if option['value']!='revise_scope'}=={
                'buyers':'全部购卡用户','payers':'窗口付费用户'}
            pending_record=manager.get(sid)._confirmation_runtime().get(sid,active['confirmation_id'])
            authored=pending_record.resolution_params['necessary_scope']['choices']
            assert {choice['value']:choice['results'][0]['scope'] for choice in authored}=={
                value:_f1_original_rate_scope(value,days) for value in ['buyers','payers']}
            choice='payers' if case=='choose_payers' else 'buyers';payload={'session_id':sid,'confirmation_id':active['confirmation_id'],'expected_version':active['version'],'idempotency_key':'f1_once','user_response':choice}
            final=events(http.post('/api/chat/resume',json=payload));calls=list(model.calls);replay=events(http.post('/api/chat/resume',json=payload));assert model.calls==calls and [v['status'] for k,v in replay if k=='turn_end']==['completed'];assert choice in model.received_answers
        else:assert not any(k=='confirmation_required' for k,v in first)
        expected={'known30':(1/3,(1,3)),'known7':(0.,(0,3)),'due':(.5,(1,2)),'choose_buyers':(1/3,(1,3)),'choose_payers':(.5,(2,4))}[case];old_message,old_answer,old_value=check(http,final,*expected)
        if case=='known30':
            replacement='载入本次附件命名为f1_payments_v2，仅当前业务用该版本替换f1_payments，保留原件；继续仅计算2026-09-01至2026-09-30这30天的复购率，分母仍为全部购卡用户，不因换版重复问已明确口径。'
            newer=payments[payments['order_id']!='p2'].copy();raw=newer.to_csv(index=False).encode('utf-8');ticket=http.post('/api/upload',data={'file':(io.BytesIO(raw),'payments_v2.csv')},content_type='multipart/form-data').get_json()
            model.replacing=True;model.relations={'f1_payments':'replace'};model.tickets={'f1_payments':ticket};model.delegate.content=replacement;model.delegate.step=0
            changed=timed_events('source_replacement',lambda:http.post('/api/chat',json={'session_id':sid,'message':replacement,'uploads':[ticket]}));new_message,new_answer,new_value=check(http,changed,0.,(0,3))
            assert old_value['basis_refs'][0]['data_identities']!=new_value['basis_refs'][0]['data_identities']
            state=manager.get(sid).context.analysis_state
            owner=next(r for r in state.answer_requirements if r['id']==state.active_business_requirement_id)
            assert set(owner['source_data_identities'])=={'f1_cards','f1_payments_v2'}
            assert read_answer(sid,old_message['answer_ref'])==old_answer
        if case=='choose_buyers':
            original_record=manager.get(sid)._confirmation_runtime().get(sid,active['confirmation_id']).to_dict()
            renewal='现在改为到期续购率，30天窗口仍为2026-09-01至2026-09-30；分子仅计到期当日或以后且截至观察日的renewal用户；分母尚未选定，请在窗口内已到期用户与全部购卡用户间提问。'
            model.replacing=True;model.tickets={};model.question={'question':'到期续购分母采用窗口内已到期用户还是全部购卡用户？','confirmation_type':'metric_scope','blocking_reason':'分母2或3会改变到期续购率，旧复购分母不能代替。','options':[{'label':'窗口内已到期用户','value':'expired'},{'label':'全部购卡用户','value':'all_cards'}]};model.asked=False;model.renewal_choice=True;model.delegate.content=renewal;model.delegate.step=0
            model.scope_replacement={'confirmation_id':active['confirmation_id'],'scope':_f1_original_rate_scope('buyers',days)}
            proposed=events(http.post('/api/chat',json={'session_id':sid,'message':renewal}));new_active=http.get('/api/sessions/'+sid).get_json()['active_confirmation']
            assert new_active and new_active['confirmation_id']!=active['confirmation_id'] and renewal in new_active['question']
            assert {option['value'] for option in new_active['options']}=={'expired','all_cards','revise_scope'}
            next_record=manager.get(sid)._confirmation_runtime().get(sid,new_active['confirmation_id'])
            alternatives=next_record.resolution_params['necessary_scope']['choices']
            assert {choice['value']:choice['results'][0]['scope'] for choice in alternatives}=={
                value:_f1_original_rate_scope(value,days) for value in ['expired','all_cards']}
            assert all(choice['results'][0]['replaces']['scope']==_f1_original_rate_scope('buyers',days)
                for choice in alternatives)
            new_final=events(http.post('/api/chat/resume',json={'session_id':sid,'confirmation_id':new_active['confirmation_id'],'expected_version':new_active['version'],'idempotency_key':'f1_due_once','user_response':'expired'}))
            mode='renewal';check(http,new_final,.5,(1,2))
            assert manager.get(sid)._confirmation_runtime().get(sid,active['confirmation_id']).to_dict()==original_record
            assert read_answer(sid,old_message['answer_ref'])==old_answer and 'expired' in model.received_answers
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+sid).get_json()
    assert any(m.get('answer_ref')==phases[-1]['saved']['messages'][-1]['answer_ref'] for m in cold['messages'])
    (tmp_path/'f1-normal-final.json').write_text(json.dumps({'case':case,'phases':phases,'tickets':model.tickets,'received_answers':model.received_answers,'cold':cold,'Provider':0,'remote_MCP':0,'visual':'unassessed'},ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('cost',['coupon','both','missing','wrong_cost','tampered'])
def test_f1_original_cost_definition_missing_column_and_parameter_refusal_cross_interfaces(engine,tmp_path,route,cost):
    from data_agent.tools.sandbox import run_python
    from tests.test_trusted_publication_runtime import request,draft
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;content,names,frames,code,specs=_f1_card_case(cfg,cost)
    for name,frame in zip(names,frames):
        frame.to_csv(cfg.workspace_resolved/'inbox'/(name+'.csv'),index=False)
        execute(loop,'load_data',{'source':name+'.csv','name':name})
    request(loop,content,specs);args={'code':code,'inputs':list(names),
        'outputs':_declared_program_outputs(specs,omit={'付费ARPU'}|({'最终收益'} if cost=='missing' else set())),
        'business_parameters':specs[0]['scope']['parameters']}
    if cost=='wrong_cost':args['business_parameters']={'filters':{'cost_columns':['channel_cost'],'accounting_rule':'payments_plus_card_income_minus_explicit_costs'}}
    if route=='automatic':rid,result=execute(loop,'run_python',args)
    else:
        binding=loop._capture_tool_execution_binding('run_python',args);plan=loop.context.analysis_state.analysis_plan;step=plan['method_plan'][0];binding.update(plan_id=plan['id'],plan_sha256=plan['plan_sha256'],step_id=step['step_id'],requirement_ids=step['requirement_ids'],required_delivery_ids=[d['id'] for d in step['required_deliveries']])
        call=run_python(**args) if route=='direct' else registry.execute('run_python',args);result=json.loads(call) if isinstance(call,str) else call.data;rid=loop._record_turn_tool_result('run_python',call if isinstance(call,str) else call.summary,args,'f1_actual_cost',result,execution_binding=binding)
    if cost=='tampered':result['business_parameters']={'filters':{'cost_columns':[]}};_tamper(loop,cfg,rid,result)
    snapshot=snapshot_for_turn(loop);host=snapshot.as_dict();body,error=publish(loop,draft(snapshot));(tmp_path/'f1-cost-kernel.json').write_text(json.dumps({'route':route,'cost':cost,'arguments':args,'result':result,'snapshot':host,'body':body,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    if cost=='tampered':assert not host['requirements'][0]['claim_ids'] and host['requirements'][0]['gap'];return
    data=result['result_data'];assert data['复购率']==2/3 and data['人均付费金额']==100/3 and data['单次付费金额']==20
    assert set(result['dataset_reads'])==set(names) and data['对照核查']['原表未提供对照分组字段'] is True
    if cost=='missing':assert '最终收益' not in data and data['成本核查']['缺失成本列']==['coupon_cost']
    else:assert data['最终收益']==(114 if cost=='both' else 124) and data['成本核查']['缺失成本列']==[]


def _joint_python_receipt(loop, route, code, *, inputs, outputs):
    from data_agent.tools.sandbox import run_python
    args={"code":code,"inputs":inputs,"outputs":outputs}
    if route=="automatic":return execute(loop,"run_python",args,allow_error=True)
    binding=loop._capture_tool_execution_binding("run_python",args)
    plan=loop.context.analysis_state.analysis_plan;step=plan["method_plan"][0]
    binding.update(plan_id=plan["id"],plan_sha256=plan["plan_sha256"],step_id=step["step_id"],
        requirement_ids=step["requirement_ids"],required_delivery_ids=[d["id"] for d in step["required_deliveries"]])
    call=run_python(**args) if route=="direct" else registry.execute("run_python",args)
    result=json.loads(call) if isinstance(call,str) else call.data or json.loads(call.summary)
    rid=loop._record_turn_tool_result("run_python",call if isinstance(call,str) else call.summary,args,
        "joint_actual_"+str(len(loop.context.analysis_state.tool_receipts)),result,execution_binding=binding)
    return rid,result


@pytest.mark.parametrize("route",["direct","registry","automatic"])
def test_original_m03_negated_retention_actual_revenue_cross_interfaces(engine,tmp_path,monkeypatch,route):
    from tests.support.legacy_analysis.method_playbooks import choose_playbook
    from data_agent.agent.intent import TurnIntent
    from tests.test_trusted_publication_runtime import request,draft
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    monkeypatch.setattr("tests.support.legacy_analysis.llm_playbook.select_playbook_llm",lambda **kw:None)
    loop,cfg=engine;_,names,frames,code,specs=_f1_card_case(cfg,"coupon")
    for name,frame in zip(names,frames):
        frame.to_csv(cfg.workspace_resolved/"inbox"/(name+".csv"),index=False);execute(loop,"load_data",{"source":name+".csv","name":name})
    content="不要分析留存，只分析省钱卡的收益构成；支付金额加购卡收入减coupon_cost，不推断因果。"
    specs=[d for d in specs if d["scope"]["metrics"] in [["最终收益"],["成本核查"]]]
    for d in specs:d["scope"].pop("parameters",None)
    request(loop,content,specs);code+="\nresult={'最终收益':result['最终收益'],'成本核查':result['成本核查']}\nresult\n"
    rid,raw=_joint_python_receipt(loop,route,code,inputs=names,outputs=[{'key':'最终收益','kind':'measurement'},{'key':'成本核查','kind':'table'}]);snapshot=snapshot_for_turn(loop);host=snapshot.as_dict();body,error=publish(loop,draft(snapshot))
    selected=choose_playbook(content,TurnIntent("directed_analysis","clear","data_loaded","execute","run_analysis","ready"),has_data=True)
    (tmp_path/"m03-cross.json").write_text(json.dumps({"route":route,"receipt":rid,"raw":raw,"host":host,"body":body,"selection":vars(selected),"error":error,"Provider":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    assert selected.primary_playbook_id in {"revenue_profitability","product_feature_analysis","effect_evaluation"}
    assert raw["result_data"]["最终收益"]==124. and any(r['gap'] is not None for r in host['requirements'] if not r['withdrawn'])
    assert all(d["scope"]["metrics"] in [["最终收益"],["成本核查"]] for d in loop.context.analysis_state.analysis_plan["method_plan"][0]["required_deliveries"])
    assert not any(r["tool_name"] in {"curve_fitting","cohort_analysis"} for r in loop.context.analysis_state.tool_receipts)


def test_original_m03_normal_negated_retention_original_revenue_only(engine,tmp_path):
    _,cfg=engine;_,names,frames,code,specs=_f1_card_case(cfg,"coupon")
    content="加载四表，"+"、".join("将其命名为"+n for n in names)+"；不要分析留存，只分析省钱卡的收益构成；支付金额加购卡收入减coupon_cost，不推断因果。"
    specs=[d for d in specs if d["scope"]["metrics"] in [["最终收益"],["成本核查"]]]
    code+="\nresult={'最终收益':result['最终收益'],'成本核查':result['成本核查']}\nresult\n"
    actions,summary=_native_accounting_actions(names,['coupon_cost'],'native_revenue')
    model=_NativeOriginalModel(content,'',actions[-1][0],actions[-1][1],[],actions[:-1],business_datasets=names,batch_actions=True)
    loop,answer=_joint_http_answer(engine,tmp_path,model,names,frames,"original_m03_revenue")
    assert answer["requirement_outcomes"][0]["status"]=="answered"
    tables=[c['value'] for c in answer['source_snapshot']['claims'] if c['target'].get('dataset')==summary and c['basis_refs'][0]['result_path']==['data']]
    assert tables and tables[0][0]['最终收益']==124. and '124' in answer['body']
    assert tables[0][0]['amount_sum']==100. and tables[0][0]['card_amount_sum']==30. and tables[0][0]['coupon_cost_sum']==6.
    assert all(r['tool_name'] not in {'run_python','curve_fitting','cohort_analysis'} for r in loop.context.analysis_state.tool_receipts)
    assert 'record_analysis_plan' not in model.calls and len(loop.context.analysis_state.answer_requirements)==1
