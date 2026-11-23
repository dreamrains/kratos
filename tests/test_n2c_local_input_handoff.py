"""Ticket-bound input is parsed only after the original C14 and real admission."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from copy import deepcopy
import io

import pytest

from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.execution_authorization import require_tool_permission
from tests.test_shared_contract_normal_chains import _Main, _app, _events
from tests.test_n2_request_delivery import RemainingReview
from tests.test_trusted_publication_semantics import engine  # noqa: F401


@pytest.mark.parametrize('fault',['current','ascii','named_file','wrong_alias','multiple','duplicate_filename',
                                'wrong_file','occupied_alias','deny_source','deny_alias','deny_load','deny_statistics',
                                'only_deny_statistics','generic_standby','longer_alias','quoted_longer_alias','possessive',
                                'standby','negative','corrected_read','corrected_then_denied'])
def test_explicit_alias_source_and_input_share_exact_binding_but_own_their_prohibitions(fault):
    from data_agent.agent.request_requirements import upload_input_requested,original_analysis_clauses
    original='分析上传文件，将其命名为原始金额；计算amount均值。'
    if fault in {'corrected_read','corrected_then_denied'}:
        original='不要读取amount.csv。更正：读取amount.csv。'+original
    if fault=='corrected_then_denied':original+='不要读取amount.csv。'
    uploads={'amount':{'filename':'amount.csv'}};target='原始金额'
    if fault=='ascii':original=original.replace('原始金额','original_amount');target='original_amount'
    if fault=='named_file':original=original.replace('上传文件','amount.csv')
    if fault=='wrong_alias':target='另一个金额'
    if fault=='multiple':uploads['backup']={'filename':'backup.csv'}
    if fault=='duplicate_filename':uploads['another_amount']={'filename':'amount.csv'}
    if fault=='wrong_file':original=original.replace('上传文件','wrong.csv')
    if fault=='occupied_alias':uploads['原始金额']={'filename':'backup.csv'}
    if fault=='deny_source':original+='不要读取amount.csv。'
    if fault=='deny_alias':original+='不要读取原始金额。'
    if fault=='deny_load':original+='不要加载原始金额。'
    if fault=='deny_statistics':original+='不要统计原始金额。'
    if fault=='only_deny_statistics':original=original.replace('计算amount均值。','不要统计原始金额。')
    if fault=='generic_standby':original+='上传文件仅供备用。'
    if fault=='longer_alias':original+='不要读取原始金额备份。'
    if fault=='quoted_longer_alias':original+='不要读取“原始金额备份”。'
    if fault=='possessive':original+='不要读取原始金额的数据。'
    if fault=='standby':original=original.replace('分析上传文件','上传文件仅供备用')
    if fault=='negative':original='不要'+original
    root={'original_text':original,'request_upload_sources':uploads}
    current=fault in {'current','ascii','named_file','longer_alias','quoted_longer_alias','corrected_read'}
    assert upload_input_requested(root,'amount','load_data',target) is (current or fault in {'deny_statistics','only_deny_statistics'})
    assert bool(original_analysis_clauses(root,target)) is (current or fault=='deny_load')


@pytest.mark.parametrize('fault',['current','wrong_alias','multiple','deny_alias','deny_statistics','only_deny_statistics',
                                'generic_standby','longer_alias','quoted_longer_alias','possessive',
                                'corrected_read','corrected_then_denied'])
def test_actual_alias_load_never_guesses_a_ticket_or_overrides_read_prohibition(engine,fault):
    from data_agent.agent.context import use_agent_context
    main=_Main([],[]);review=RemainingReview();review.authorization_permissions='all'
    app,manager=_app(main,review);sid='alias_'+fault
    original='分析上传文件，将其命名为原始金额；计算amount均值。'
    if fault in {'corrected_read','corrected_then_denied'}:
        original='不要读取amount.csv。更正：读取amount.csv。'+original
    if fault=='corrected_then_denied':original+='不要读取amount.csv。'
    if fault=='deny_alias':original+='不要读取原始金额。'
    if fault=='deny_statistics':original+='不要统计原始金额。'
    if fault=='only_deny_statistics':original=original.replace('计算amount均值。','不要统计原始金额。')
    if fault=='generic_standby':original+='上传文件仅供备用。'
    if fault=='longer_alias':original+='不要读取原始金额备份。'
    if fault=='quoted_longer_alias':original+='不要读取“原始金额备份”。'
    if fault=='possessive':original+='不要读取原始金额的数据。'
    target='另一个金额' if fault=='wrong_alias' else '原始金额'
    with app.test_client() as http:
        tickets=[http.post('/api/upload',data={'file':(io.BytesIO(raw),filename)},content_type='multipart/form-data').get_json()
                 for raw,filename in [(b'amount\n10\n20\n','amount.csv')]+([(b'amount\n999\n','backup.csv')] if fault=='multiple' else [])]
        main.actions=[('load_data',{'source':'upload:'+tickets[0]['upload_id'],'name':target})]
        if fault=='multiple':review.authorization_permissions='none'
        if fault=='wrong_alias':
            review.authorization_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['data_input'],'fields':None,'row_scope':None,'allow_derived':True} for _source_name in []],
        'operations':['data_input'],
        'parameter_limits':[{'tool':'load_data','parameter':'name','values':['原始金额']}],
        'files':[{'path':'upload:'+tickets[0]['upload_id'],'sha256':'sha256:'+tickets[0]['sha256'].removeprefix('sha256:')}],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
        review.review_originals.add(original)
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':tickets,'message':original}))
    loop=manager.get(sid)
    loads=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_data']
    if fault in {'current','deny_statistics','only_deny_statistics','longer_alias','quoted_longer_alias','corrected_read'}:
        assert len(loads)==1,events
        assert loads[0]['arguments']=={'source':'upload:'+tickets[0]['upload_id'],'name':target}
        assert loads[0]['operation_binding']['input_file']['sha256']==tickets[0]['sha256']
        with use_agent_context(loop.context):assert loop.context.workspace.get(target)['amount'].tolist()==[10,20]
        assert len(review.authorization_requests)==1
    else:
        assert not loads
        assert any(k=='tool_issue' and v['code']=='execution_not_authorized' for k,v in events)


@pytest.mark.parametrize('multiple',[False,True])
@pytest.mark.parametrize('restriction',['','不要加载任何附件。','不要读取或加载所有附件。'])
def test_explicit_load_consumes_later_attachment_prohibition_before_local_license(engine,multiple,restriction,monkeypatch):
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from tests.support.publication_inputs import read_original_frame
    main=_Main([],[]);review=RemainingReview();review.authorization_permissions='all'
    app,manager=_app(main,review)
    sid='load_later_prohibition'
    before_dispatch=[];parsed=[]
    reader=pd.read_csv
    def parse(*args,**kwargs):
        parsed.append(len(review.authorization_requests))
        return reader(*args,**kwargs)
    monkeypatch.setattr(pd,'read_csv',parse)
    invoke=AgentLoop._invoke_tool
    def observed(loop,call,*args,**kwargs):
        if loop.session_id==sid and call.name=='load_data':
            before_dispatch.append(deepcopy(loop.context.workspace._publication_source_identities()))
        return invoke(loop,call,*args,**kwargs)
    monkeypatch.setattr(AgentLoop,'_invoke_tool',observed)
    names=['a','b'] if multiple else ['a']
    original=('加载附件，将其命名为a和将其命名为b。' if multiple else '加载a.csv将其命名为a。')+restriction
    with app.test_client() as http:
        tickets=[http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n'),n+'.csv')},
            content_type='multipart/form-data').get_json() for n in names]
        main.actions=[('load_data',{'source':'upload:'+ticket['upload_id'],'name':name})
            for name,ticket in zip(names,tickets)]
        review.review_originals.add(original)
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':original,'uploads':tickets}))
    loop=manager.get(sid)
    loads=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_data']
    with use_agent_context(loop.context):
        if restriction:
            assert not loads and before_dispatch and not parsed,events
            assert loop.context.workspace._publication_source_identities()==before_dispatch[0]
            issues=[m['tool_issue'] for m in loop.messages if m.get('name')=='load_data' and m.get('tool_issue')]
            assert len(issues)==len(names) and all(i['code']=='execution_not_authorized' and i['phase']=='admission' for i in issues)
        else:
            assert len(loads)==len(names) and len(review.authorization_requests)==1,events
            assert parsed and set(parsed)=={1},'Parsing must begin after the original once-only C14'
            assert not any(kind=='error' for kind,_ in events),events
            assert all(read_original_frame(loop,n)['amount'].tolist()==[10] for n in names)


def test_local_load_handoff_rechecks_the_original_ticket_and_actual_before_write_identity(engine):
    main = _Main([], [])
    reviewer = RemainingReview()
    reviewer.authorization_permissions = 'all'
    app, manager = _app(main, reviewer)
    sid = 'local_load_handoff'
    with app.test_client() as http:
        uploaded = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n10\n20\n'), 'prior.csv')},
                             content_type='multipart/form-data').get_json()
        other = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n999\n'), 'other.csv')},
                          content_type='multipart/form-data').get_json()
        consume = {'name': 'local_source_doubled', 'record_count': False, 'sum_columns': ['doubled']}
        main.actions = [
            ('load_data', {'source': 'upload:' + uploaded['upload_id'], 'name': 'local_source'}),
            ('start_analysis', {'datasets': ['local_source']}),
            ('derive_field', {'name': 'local_source', 'field_name': 'doubled', 'expression': 'amount * 2'}),
            ('describe_dataset', consume),
        ]
        main.batch_actions = True
        main.coalesce_tools = {name for name, _ in main.actions}
        reviewer.review_originals.add('请将prior.csv加载为local_source。另将local_source的amount乘2派生成doubled，报告派生合计。')
        events = _events(http.post('/api/chat', json={'session_id': sid, 'uploads': [uploaded],
            'message': '请将prior.csv加载为local_source。另将local_source的amount乘2派生成doubled，报告派生合计。'}))
    end, = [row for name, row in events if name == 'turn_end']
    assert end['status'] == 'completed', events
    loop = manager.get(sid)
    state = loop.context.analysis_state
    loaded, = [r for r in state.tool_receipts if r['tool_name'] == 'load_data']
    root = next(r for r in state.answer_requirements if r['id'] == loaded['request_requirement_id'])
    assert len(reviewer.authorization_requests) == 1
    from data_agent.agent.publication.facts import load_execution_binding
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        dispatch=load_execution_binding(loop.context,loaded)
    assert dispatch['execution_authorization_ref']==root['execution_authorization']['request_ref']
    assert dispatch['operation_binding']['input_file']['sha256']==uploaded['sha256']
    assert any(r['tool_name'] == 'describe_dataset' and r['arguments'] == consume for r in state.tool_receipts)
    from data_agent.config import get_config
    import json
    result_receipt = next(r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset')
    result = json.loads((get_config().sessions_resolved / sid / result_receipt['detail_ref']['path']).read_text('utf-8'))
    assert next(c for c in result['field_statistics'] if c['name'] == 'doubled')['stats']['sum'] == 60
    with use_agent_context(loop.context):
        with pytest.raises(ContractError):
            require_tool_permission(loop,'describe_dataset',{'name':'invented_alias','record_count':True})
    for fault in ('sha', 'source_id', 'existing_alias', 'other_ticket'):
        row = deepcopy(loaded)
        if fault in {'sha', 'source_id'}:
            row['operation_binding']['input_file']['sha256' if fault == 'sha' else 'source_id'] = 'sha256:' + '0' * 64
        elif fault == 'existing_alias':
            row['operation_binding']['target_before'] = {'version_id': 'already_exists'}
        else:
            row['arguments']['source'] = 'upload:' + other['upload_id']
        with use_agent_context(loop.context):
            with pytest.raises(ContractError):
                load_execution_binding(loop.context,row)
    before = len(state.tool_receipts)
    own_request = loaded['request_requirement_id']
    loaded['request_requirement_id'] = 'another_request'
    try:
        with pytest.raises(ContractError):
            require_tool_permission(loop, 'describe_dataset', consume)
    finally:
        loaded['request_requirement_id'] = own_request
    assert len(state.tool_receipts) == before


@pytest.mark.parametrize('prefix',['文件','附件','本轮附件','本附件'])
@pytest.mark.parametrize('filename',['a.csv','b.csv'])
@pytest.mark.parametrize('quote',['','`'])
def test_later_named_file_prohibition_keeps_the_actual_source_boundary(prefix,filename,quote):
    from data_agent.agent.request_requirements import upload_input_requested
    root={'request_upload_sources':{'a':{'filename':'a.csv'}},
          'original_text':'加载a.csv将其命名为a。不要加载'+prefix+quote+filename+quote+'。'}
    assert upload_input_requested(root,'a','load_data','a') is (filename!='a.csv')


@pytest.mark.parametrize('fault',['current','multiple','duplicate_filename','wrong_alias','negative','standby','forbidden',
                                'only_statistics','only_analysis'])
def test_this_attachment_alias_keeps_single_ticket_and_original_prohibitions(fault):
    from data_agent.agent.request_requirements import upload_input_requested,_analysis_source_excluded
    original='请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。'
    uploads={'M06-promo':{'filename':'M06-promo.csv'}}
    if fault in {'multiple','duplicate_filename'}:
        uploads['other']={'filename':'M06-promo.csv' if fault=='duplicate_filename' else 'other.csv'}
    if fault=='negative':original='不要'+original
    if fault=='standby':original+='本附件仅供备用。'
    if fault=='forbidden':original+='不要读取或加载本附件。'
    if fault=='only_statistics':original+='不要统计本附件。'
    if fault=='only_analysis':original+='不要分析本附件。'
    target='another_alias' if fault=='wrong_alias' else 'm06_promo'
    root={'original_text':original,'request_upload_sources':uploads}
    assert upload_input_requested(root,'M06-promo','load_data',target) is (fault in {'current','only_statistics','only_analysis'})
    if len(uploads)>1:assert not upload_input_requested(root,'other','load_data',target)
    if fault in {'standby','forbidden','only_statistics','only_analysis'}:
        identity={'source_origins':[{'source_id':'actual-fixture-ticket'}]}
        uploads['M06-promo']['identity']=identity
        assert _analysis_source_excluded(original,'M06-promo',uploads,[])
        assert _analysis_source_excluded(original,'m06_promo',uploads,[],identity=identity)


@pytest.mark.parametrize('restriction',['不要统计本附件。','不要分析本附件。','不要读取或加载本附件。'])
@pytest.mark.parametrize('consumer',['describe_dataset','run_python','ask_user_question'])
def test_this_attachment_prohibitions_follow_actual_load_alias_before_computation(engine,monkeypatch,restriction,consumer):
    from data_agent.tools.registry import registry
    main=_Main([],[]);review=RemainingReview();app,manager=_app(main,review)
    sid='this_attachment_'+str(len(restriction))
    calls=[]
    monkeypatch.setattr(registry,'_before_hooks',[*registry._before_hooks,
        lambda name,args:calls.append(name)])
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n'+b'10\n'*12),'M06-promo.csv')},
            content_type='multipart/form-data').get_json()
        argument={'name':'m06_promo','record_count':True,'sum_columns':['amount']}
        if consumer=='run_python':argument={'code':"result = {'checks': []}",'inputs':['m06_promo'],
            'outputs':[{'key':'checks','kind':'table'}]}
        if consumer=='ask_user_question':argument={'question':'请确认amount字段含义',
            'measurement_mapping':{'exact_span':'amount','dataset':'m06_promo','column':'amount'}}
        assert not registry.get(consumer).argument_errors(argument)
        main.actions=[('load_data',{'source':'upload:'+ticket['upload_id'],'name':'m06_promo'}),
            ('start_analysis',{'datasets':['m06_promo']}),(consumer,argument)]
        review.review_originals.add('请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。'+restriction)
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':[ticket],
            'message':'请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。'+restriction}))
    state=manager.get(sid).context.analysis_state
    loads=[r for r in state.tool_receipts if r['tool_name']=='load_data']
    assert len(loads)==(0 if '读取' in restriction else 1),events
    if loads:
        assert loads[0]['arguments']=={'source':'upload:'+ticket['upload_id'],'name':'m06_promo'}
        assert loads[0]['operation_binding']['input_file']['sha256']==ticket['sha256']
    assert consumer not in calls
    assert not any(r['tool_name']==consumer for r in state.tool_receipts)
    assert any(kind=='tool_issue' for kind,_ in events)
    assert len(review.authorization_requests)<=1


@pytest.mark.parametrize('filename',['M06-promo.csv','本附件.csv','this attachment.csv','本轮附件.csv'])
@pytest.mark.parametrize('prohibited',['backup.csv','本附件.csv','this attachment.csv','本轮附件.csv'])
def test_attachment_words_inside_a_full_filename_keep_exact_ticket_identity(filename,prohibited):
    from data_agent.agent.request_requirements import upload_input_requested,_analysis_source_excluded
    original='请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。不要读取'+prohibited+'。'
    uploads={'current_ticket':{'filename':filename}}
    root={'original_text':original,'request_upload_sources':uploads}
    assert upload_input_requested(root,'current_ticket','load_data','m06_promo') is (filename!=prohibited)
    assert _analysis_source_excluded(original,'current_ticket',uploads,[]) is (filename==prohibited)


@pytest.mark.parametrize('filename',['M06-promo.csv','本附件.csv'])
def test_full_attachment_filename_matches_only_the_actual_uploaded_file_through_http(engine,filename):
    main=_Main([],[]);review=RemainingReview();app,manager=_app(main,review)
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n'+b'10\n'*12),filename)},
            content_type='multipart/form-data').get_json()
        main.actions=[('load_data',{'source':'upload:'+ticket['upload_id'],'name':'m06_promo'}),
            ('start_analysis',{'datasets':['m06_promo']}),
            ('describe_dataset',{'name':'m06_promo','record_count':True,'sum_columns':['amount']})]
        review.review_originals.add('请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。不要读取本附件.csv。')
        events=_events(http.post('/api/chat',json={'session_id':'exact_attachment_filename','uploads':[ticket],
            'message':'请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。不要读取本附件.csv。'}))
    state=manager.get('exact_attachment_filename').context.analysis_state
    loads=[r for r in state.tool_receipts if r['tool_name']=='load_data']
    measured=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    if filename=='本附件.csv':
        assert not loads and not measured,events
    else:
        assert len(loads)==len(measured)==1,events
        assert loads[0]['operation_binding']['input_file']['sha256']==ticket['sha256']
        assert measured[0]['arguments']=={'name':'m06_promo','record_count':True,'sum_columns':['amount']}
        from data_agent.agent.publication.native import resolve_native_products
        from data_agent.agent.context import use_agent_context
        loop=manager.get('exact_attachment_filename')
        with use_agent_context(loop.context):
            claims,_=resolve_native_products(session_id=loop.session_id,receipt_id=measured[0]['id'])
        assert {c['target']['statistic']:c['value'] for c in claims
            if c['target'].get('statistic') in {'rows','sum'}}=={'rows':12,'sum':120}


def test_actual_input_handoff_refuses_external_version_before_next_computation(engine,monkeypatch):
    import pandas as pd
    from tests.support.publication_inputs import read_original_frame
    from tests.support.source_units import external_source_write
    from data_agent.agent.loop import AgentLoop
    from data_agent.tools.registry import registry
    main=_Main([],[]);review=RemainingReview();app,manager=_app(main,review)
    original_invoke=AgentLoop._invoke_tool
    observed=[];physical=[];sid='late_c14_external_write'
    monkeypatch.setattr(registry,'_before_hooks',[*registry._before_hooks,
        lambda name,args:physical.append(name)])
    def external_write(loop,call,*args,**kwargs):
        events=list(original_invoke(loop,call,*args,**kwargs))
        if loop.session_id==sid and call.name=='load_data':
            loads=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_data']
            assert len(loads)==1
            require_tool_permission(loop,'describe_dataset',{'name':'m06_promo','record_count':True,'sum_columns':['amount']})
            before=deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
            external_source_write(loop,'m06_promo',pd.DataFrame({'amount':[999]*12}))
            assert read_original_frame(loop,'m06_promo')['amount'].tolist()==[999]*12
            assert not loop.context.workspace._receipt_identity_matches('m06_promo',before)
            observed.append(deepcopy(loads[0]))
        return events
    monkeypatch.setattr(AgentLoop,'_invoke_tool',external_write)
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n'+b'10\n'*12),'M06-promo.csv')},
            content_type='multipart/form-data').get_json()
        main.actions=[('load_data',{'source':'upload:'+ticket['upload_id'],'name':'m06_promo'}),
            ('start_analysis',{'datasets':['m06_promo']}),
            ('describe_dataset',{'name':'m06_promo','record_count':True,'sum_columns':['amount']})]
        review.review_originals.add('请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。不要读取本附件.csv。')
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':[ticket],
            'message':'请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。不要读取本附件.csv。'}))
    state=manager.get(sid).context.analysis_state
    assert len(observed)==len(review.authorization_requests)==1,events
    assert 'describe_dataset' not in physical
    assert not any(r['tool_name']=='describe_dataset' for r in state.tool_receipts)
    assert observed[0] in state.tool_receipts
    assert observed[0]['operation_binding']['input_file']['sha256']==ticket['sha256']
    root=next(r for r in state.answer_requirements if r.get('request_root'))
    assert root['execution_authorization']['status']=='decided'


def test_default_load_name_replaces_the_real_business_source_without_alias_bridge(engine,tmp_path):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_shared_contract_normal_chains import _raw,_answer,_cold_refresh_export
    _,cfg=engine
    first=_Main([('start_analysis',{'datasets':['orders']}),
        ('describe_dataset',{'name':'orders','record_count':True})],[])
    review=RemainingReview()
    app,manager=_app(first,review);sid='default_load_source'
    with app.test_client() as http:
        original=http.post('/api/upload',data={'file':(io.BytesIO(_raw('orders-v1.csv')),'orders-v1.csv')},
            content_type='multipart/form-data').get_json()
        first.tickets={'orders':original}
        review.review_originals.add('加载附件将其命名为orders；报告orders的记录数。')
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':[original],
            'message':'加载附件将其命名为orders；报告orders的记录数。'}))
        loop,old_message,old=_answer(http,manager,sid,events)
        old_path=cfg.sessions_resolved/sid/old_message['answer_ref']['path'];old_bytes=old_path.read_bytes()
        assert any(c['value']==12 and c['target'].get('statistic')=='rows' for c in old['source_snapshot']['claims'])
        uploaded=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n'),'new-source.csv')},
            content_type='multipart/form-data').get_json()
        load={'source':'upload:'+uploaded['upload_id']}
        main=_Main([('load_data',load),('replace_current_analysis_source',{'data':'orders','replacement':'main'}),
            ('describe_dataset',{'name':'main','record_count':True})],[
                {'kind':'claim','tool':'describe_dataset','dataset':'main','statistic':'rows'},
                {'kind':'effect','action':'load_data'},{'kind':'effect','action':'replace_current_analysis_source'}])
        main.batch_actions=True
        main.coalesce_tools={'replace_current_analysis_source','describe_dataset'}
        next_review=RemainingReview(originals=['加载附件将其命名为orders；报告orders的记录数。'])
        next_review.authorization_permissions=('load_data','replace_current_analysis_source','describe_dataset','tool_search')
        loop.client,loop.auxiliary_llm_client=main,next_review
        next_review.review_originals.add('把本轮附件加载为main，将orders业务改用main；仍报告记录数，保留原答。')
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':[uploaded],
            'message':'把本轮附件加载为main，将orders业务改用main；仍报告记录数，保留原答。'}))
        loop,message,answer=_answer(http,manager,sid,events)
    receipt,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_data' and r['arguments']==load]
    assert 'name' not in receipt['arguments']
    assert receipt['operation_binding']['operation']['arguments']['name']=='main'
    assert receipt['operation_binding']['input_file']['sha256']==uploaded['sha256']
    with use_agent_context(loop.context):
        require_tool_permission(loop,'describe_dataset',{'name':'main','record_count':True})
        assert loop.context.workspace.get('main')['amount'].tolist()==[10,20]
        assert loop.context.workspace.get('orders')['amount'].tolist()==[10]*6+[20]*6
        current=loop.context.workspace._publication_data_identity('main')
        assert receipt['data_identities']['main']==current
    assert any(c['value']==2 and c['target'].get('dataset')=='main' and c['target'].get('statistic')=='rows'
               for c in answer['source_snapshot']['claims'])
    assert all(o['status'] in {'answered','withdrawn'} for o in answer['requirement_outcomes'])
    assert len(next_review.authorization_requests)==1
    assert read_answer(sid,old_message['answer_ref'])==old and old_path.read_bytes()==old_bytes
    assert _cold_refresh_export(cfg,sid,message,answer)['export_sha256']


@pytest.mark.parametrize('fault',['current','report_count','explicit_load_list','swapped_ticket','duplicate_position',
                                'named_only','read_forbidden','cardinal_read_forbidden','conflicting_load_list'])
def test_original_ordinal_aliases_bind_actual_ticket_order_before_any_alias_write(engine,fault):
    from data_agent.agent.context import use_agent_context
    main=_Main([],[]);review=RemainingReview()
    # An alias-only request grants no file reading. C14 owns this semantic
    # decision; the host still checks actual positions and explicit prohibitions.
    review.authorization_permissions='none' if fault=='named_only' else 'all'
    app,manager=_app(main,review);sid='ordinal_alias_'+fault
    with app.test_client() as http:
        tickets=[http.post('/api/upload',data={'file':(io.BytesIO(raw),'same.csv')},
            content_type='multipart/form-data').get_json() for raw in [b'amount\n10\n',b'amount\n20\n']]
        indices=[1,0] if fault=='swapped_ticket' else [0,1]
        main.actions=[('load_data',{'source':'upload:'+tickets[index]['upload_id'],'name':alias})
            for index,alias in zip(indices,['first','second'])]
        first='第二' if fault=='duplicate_position' else '第一'
        declaration=first+'份附件将其命名为first，第二份附件将其命名为second'
        message=declaration+'；仅加载这两份附件，不做统计。'
        if fault=='report_count':message=declaration+'；报告两份已加载对象各自记录数。'
        if fault=='explicit_load_list':message=declaration+'；加载first、second两份附件。'
        if fault=='named_only':message=declaration+'。'
        if fault=='read_forbidden':message=declaration+'；报告两份已加载对象各自记录数；不要读取或加载任何附件。'
        if fault=='cardinal_read_forbidden':message='加载first、second两份附件。不要读取任何附件。'
        if fault=='conflicting_load_list':message=declaration+'；加载second、first两份附件。'
        review.review_originals.add(message)
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':tickets,'message':message}))
    loop=manager.get(sid);state=loop.context.analysis_state
    loads=[r for r in state.tool_receipts if r['tool_name']=='load_data']
    with use_agent_context(loop.context):
        if fault in {'current','report_count','explicit_load_list'}:
            assert len(loads)==2
            for index,alias in enumerate(['first','second']):
                receipt=next(r for r in loads if r['arguments']['name']==alias)
                assert receipt['arguments']['source']=='upload:'+tickets[index]['upload_id']
                assert receipt['operation_binding']['input_file']['sha256']==tickets[index]['sha256']
                assert loop.context.workspace.get(alias)['amount'].tolist()==[10 if index==0 else 20]
        else:
            assert not loads and not loop.context.workspace.exists('first') and not loop.context.workspace.exists('second')
            issues=[v for k,v in events if k=='tool_issue']
            assert len(issues)==2 and all(v['code']=='execution_not_authorized' for v in issues)


@pytest.mark.parametrize('quoted,accepted', [('orders', True), ('otherorders', False),
                                          ('myorders', False), ('orders_archive', False)])
def test_explicit_open_method_quote_requires_exact_dataset_token(engine, quoted, accepted):
    from data_agent.agent.request_requirements import bind_proposed_analysis_obligations

    loop, _ = engine
    original = f'请评估 {quoted} 的变化。'
    root = {'original_text': original, 'request_upload_sources': {}}
    arguments = {'datasets':['orders'], 'obligations':[{'dataset':'orders','source_text':original}]}
    before = deepcopy(loop.context.analysis_state.answer_requirements)
    if accepted:
        sources, bindings, proposed = bind_proposed_analysis_obligations(loop, root, arguments)
        assert sources == {'orders':loop.context.workspace._publication_data_identity('orders')}
        assert bindings['orders']['measurements'] == []
    else:
        with pytest.raises(ContractError) as rejected:
            bind_proposed_analysis_obligations(loop, root, arguments)
        assert rejected.value.code == 'business_obligation_origin'
    assert loop.context.analysis_state.answer_requirements == before
    assert not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('original,quote', [
    ('不要分析 orders 的趋势。','分析 orders 的趋势'),
    ('请不要评估 orders 的变化。','评估 orders 的变化'),
    ('orders 只作备用。','orders 只作备用。'),
])
def test_explicit_source_quote_cannot_drop_prohibition_or_invent_an_action(engine, original, quote):
    from data_agent.agent.request_requirements import bind_proposed_analysis_obligations

    loop, _ = engine
    root = {'original_text':original,'request_upload_sources':{}}
    with pytest.raises(ContractError) as rejected:
        bind_proposed_analysis_obligations(loop,root,{
            'datasets':['orders'],'obligations':[{'dataset':'orders','source_text':quote}]})
    assert rejected.value.code == 'business_obligation_origin'
    assert not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('prefix', ['', 'other', 'my', 'other/', 'other\\'])
def test_explicit_open_method_quote_requires_exact_uploaded_filename(engine, prefix):
    from data_agent.agent.request_requirements import bind_proposed_analysis_obligations
    from data_agent.agent.request_context import current_request_root
    from tests.support.publication_runtime import kernel_request_frame
    from tests.test_upload_object_binding import _single_business_upload

    loop, _ = engine
    _single_business_upload(loop, 400, 'orders.csv')
    original = f'请评估 {prefix}orders.csv 的变化。'
    kernel_request_frame(loop, [], content=original)
    root = current_request_root(loop.context.analysis_state, loop.messages)
    dataset, = root['request_upload_sources']
    arguments = {'datasets':[dataset], 'obligations':[{'dataset':dataset,'source_text':original}]}
    before = deepcopy(loop.context.analysis_state.answer_requirements)
    if not prefix:
        sources, bindings, proposed = bind_proposed_analysis_obligations(loop, root, arguments)
        assert sources == {dataset:root['request_upload_sources'][dataset]['identity']}
        assert bindings[dataset]['measurements'] == []
    else:
        with pytest.raises(ContractError) as rejected:
            bind_proposed_analysis_obligations(loop, root, arguments)
        assert rejected.value.code == 'business_obligation_origin'
    assert loop.context.analysis_state.answer_requirements == before


@pytest.mark.parametrize('fault', ['plain', 'group', 'parent_state', 'child_state',
    'child_state_json', 'parent_mapping', 'child_mapping', 'child_upload_binding'])
def test_local_ordinary_clarification_records_answers_without_state_or_data_authority(engine, fault):
    import json
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import kernel_request_frame

    loop, _ = engine
    child = {'question':'请选择实际来源。', 'confirmation_type':'file_scope',
             'options':[{'label':'第一份', 'value':'first'}, {'label':'第二份', 'value':'second'}]}
    arguments = deepcopy(child)
    if fault == 'parent_state':
        arguments['state_updates'] = '{"stage":"complete"}'
    if fault == 'parent_mapping':
        arguments['measurement_mapping'] = {'dataset':'orders'}
    if fault in {'group', 'child_state', 'child_state_json', 'child_mapping', 'child_upload_binding'}:
        if fault == 'child_state':child['state_updates'] = {'stage':'complete'}
        if fault == 'child_state_json':child['state_updates'] = '{"stage":"complete"}'
        if fault == 'child_mapping':child['measurement_mapping'] = {'dataset':'orders'}
        if fault == 'child_upload_binding':child['upload_object_binding'] = {'dataset':'orders'}
        arguments = {'questions':json.dumps([child], ensure_ascii=False), 'confirmation_type':'file_scope'}
    frame = kernel_request_frame(loop, ['ask_user_question'], '分析 orders 的 amount 合计；请先让我确认来源，未确认前不要计算。')
    from data_agent.agent.execution_authorization import authorize_once
    from tests.support.execution_authorization import FixedAuthorizationClient
    permission={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['confirmation'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in []],
        'operations':['confirmation'],
        'parameter_limits':[{'tool':'ask_user_question','parameter':key,'values':['']}
            for key in ('state_updates','measurement_mapping')],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
    author=FixedAuthorizationClient(permitted='all',business_scope=permission)
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('original_question','ask_user_question',
        {'question':'请选择实际来源。','options':[{'label':'第一份','value':'first'}]})])
    frame=kernel_request_frame(loop,['ask_user_question'])
    state = loop.context.analysis_state
    before = deepcopy(state.to_dict())
    sources = loop.context.workspace._publication_source_identities()
    allowed = fault not in {'parent_state', 'parent_mapping'}
    with use_agent_context(loop.context):
        if allowed:
            require_tool_permission(loop, 'ask_user_question', arguments)
        else:
            with pytest.raises(ContractError) as rejected:
                require_tool_permission(loop, 'ask_user_question', arguments)
            assert rejected.value.code == ('invalid_tool_arguments' if fault=='parent_mapping' else 'execution_not_authorized')
        events = loop._invoke_tool(ToolCall('ordinary_' + fault, 'ask_user_question', arguments), 1, frame)
    assert loop.context.workspace._publication_source_identities() == sources
    assert state.stage == before['stage'] and state.active_scope == before['active_scope']
    assert not state.tool_receipts
    if allowed:
        assert any(event['type'] == 'suspended' for event in events), events
        record = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
        assert record is not None and not record.resolution_params.get('state_updates')
        if fault != 'plain':
            assert len(record.resolution_params['question_bindings']) == 1
            child_params = record.resolution_params['question_bindings'][0]['request']['resolution_params']
            assert not child_params.get('state_updates')
            assert not child_params.get('measurement_mapping') and not child_params.get('upload_object_binding')
    else:
        issues = [message['tool_issue'] for message in loop.messages if message.get('tool_issue')]
        assert issues and (fault == 'parent_mapping' or issues[-1]['code'] == 'execution_not_authorized'), events
        assert confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id) is None


@pytest.mark.parametrize('grouped', [False, True])
def test_original_21_same_name_sources_keep_global_positions_and_group_choice_through_http(engine, tmp_path, grouped):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import published_refs

    main = _Main([], [])
    review = RemainingReview()
    review.authorization_permissions = 'all'
    app, manager = _app(main, review)
    sid = 'ordinary_21_groups_' + str(grouped)
    inputs = [('unrelated', 'other.csv', 999)]
    inputs += [('sales_' + str(i), 'sales.csv', i * 10) for i in range(1, 22)]
    if grouped:inputs += [('cost_a', 'cost.csv', 100), ('cost_b', 'cost.csv', 200)]
    groups = [{'question':'请选择 sales.csv，使用全局上传顺序第2至22份中的实际文件。',
               'confirmation_type':'file_scope', 'options':[
                   {'label':f'全局第{i + 1}份 sales.csv：sales_{i}', 'value':'sales_' + str(i)}
                   for i in range(1, 22)]}]
    if grouped:
        groups.append({'question':'另请选择 cost.csv；销售组选项不能代答此组。',
                       'confirmation_type':'file_scope', 'options':[
                           {'label':f'全局第{i + 23}份 cost.csv：{name}', 'value':name}
                           for i, name in enumerate(('cost_a', 'cost_b'))]})
    card = ({'questions':json.dumps(groups, ensure_ascii=False), 'confirmation_type':'file_scope'}
            if grouped else groups[0])
    message = (('选择sales.csv与cost.csv，各自报告amount合计' if grouped else '选择sales.csv，报告amount合计')
               + '；未选择前不要计算。')
    uploads = []
    with app.test_client() as http:
        # The original large pool spans prior uploads, not one oversized request.
        for name, filename, value in inputs:
            ticket = http.post('/api/upload', data={
                'file':(io.BytesIO(f'amount\n{value}\n{2 * value}\n'.encode()), filename)},
                content_type='multipart/form-data').get_json()
            main.tickets = {name:ticket}
            review.review_originals.add(f'加载{filename}为{name}。')
            loaded = _events(http.post('/api/chat', json={'session_id':sid,
                'message':f'加载{filename}为{name}。', 'uploads':[ticket]}))
            assert [v['status'] for k, v in loaded if k == 'turn_end'] == ['completed'], loaded
            uploads.append(ticket)
        main.tickets = {}
        previous_calls=len(review.authorization_requests)
        main.actions = [('ask_user_question', card)]
        review.review_originals.add(message)
        first = _events(http.post('/api/chat', json={'session_id':sid, 'message':message}))
        assert [v['status'] for k, v in first if k == 'turn_end'] == ['suspended'], first
        active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        loop = manager.get(sid)
        assert len(review.authorization_requests)==previous_calls+1
        assert not any(r['tool_name'] in {'start_analysis', 'describe_dataset', 'compare_periods'}
                       for r in loop.context.analysis_state.tool_receipts)
        visible = json.loads(active['context']) if grouped else [active]
        assert len(visible[0]['options']) == 21
        assert [o['value'] for o in visible[0]['options']] == ['sales_' + str(i) for i in range(1, 22)]
        assert visible[0]['options'][-1]['label'].startswith('全局第22份')
        selections = ['sales_21', 'cost_b'] if grouped else ['sales_21']
        if grouped:
            store = confirmation_runtime.confirmation_service(loop)._store(sid)
            original = store.events_path.read_bytes()
            wrong = [{'question_id':q['question_id'], 'question':q['question'],
                      'answer':'sales_21', 'is_free_input':False} for q in visible]
            refused = http.post('/api/chat/resume', json={'session_id':sid,
                'confirmation_id':active['confirmation_id'], 'expected_version':active['version'],
                'idempotency_key':'cross_group_refused', 'user_response':json.dumps(wrong, ensure_ascii=False)})
            refused_events = _events(refused)
            assert any(kind == 'error' for kind, _ in refused_events), refused_events
            assert store.events_path.read_bytes() == original
            assert len(review.authorization_requests)==previous_calls+1
        main.actions = [('start_analysis', {'datasets':selections})] + [
            ('describe_dataset', {'name':name, 'record_count':False, 'sum_columns':['amount']}) for name in selections]
        main.product_filters = [{'kind':'claim', 'tool':'describe_dataset', 'dataset':name,
                                 'statistic':'sum', 'metric':'amount'} for name in selections]
        response = (json.dumps([{'question_id':q['question_id'], 'question':q['question'],
                    'answer':selected, 'is_free_input':False} for q, selected in zip(visible, selections)], ensure_ascii=False)
                    if grouped else selections[0])
        resumed = _events(http.post('/api/chat/resume', json={'session_id':sid,
            'confirmation_id':active['confirmation_id'], 'expected_version':active['version'],
            'idempotency_key':'actual_selected_inputs', 'user_response':response}))
        assert [v['status'] for k, v in resumed if k == 'turn_end'] == ['completed'], resumed
        saved = load_session(sid)
        owner = next(m for m in reversed(saved['messages']) if m.get('answer_ref'))
        answer = read_answer(sid, owner['answer_ref'])
    measured = [r['arguments']['name'] for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == 'describe_dataset']
    assert measured == selections
    assert len(review.authorization_requests)==previous_calls+1
    assert len({r['binding']['request_id'] for r in review.authorization_requests})==len(review.authorization_requests)
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert any(c['target']['dataset'] == 'sales_21' and c['value'] == 630 for c in shown), shown
    if grouped:assert any(c['target']['dataset'] == 'cost_b' and c['value'] == 600 for c in shown), shown
    assert owner['content'] == answer['body']
    (tmp_path/'original-21-source-choice.json').write_text(json.dumps({
        'inputs':inputs, 'uploads':uploads, 'first':first, 'active':active, 'resumed':resumed,
        'selected':selections, 'measured':measured, 'answer':answer, 'Provider':0},
        ensure_ascii=False, indent=2), encoding='utf-8')
@pytest.mark.parametrize('count,separator', [('两','；'),('两份','；'),('两个','和'),('2',';'),('','、')])
def test_same_named_upload_set_binds_exact_count_and_semicolon_sequence(count,separator):
    from copy import deepcopy
    from data_agent.agent.request_requirements import _declared_upload_set,upload_input_requested
    uploads={name:{'filename':name+'.csv'} for name in ('sales_a','sales_b')}
    original=f'加载{count}附件将其命名为sales_a{separator}将其命名为sales_b；分别交付amount同币合计，不合并金额。'
    root={'original_text':original,'request_upload_sources':uploads}
    before=deepcopy(root)
    assert _declared_upload_set(original,uploads) is True
    assert all(upload_input_requested(root,name,'load_data',name) for name in uploads)
    assert not upload_input_requested(root,'sales_a','load_data','sales_b')
    assert root==before


@pytest.mark.parametrize('fault',['count','leading_zero','duplicate','foreign_alias','conditional','quoted','negative','standby'])
def test_counted_upload_sequence_cannot_select_wrong_or_unrequested_inputs(fault):
    from data_agent.agent.request_requirements import _declared_upload_set,upload_input_requested
    uploads={name:{'filename':name+'.csv'} for name in ('sales_a','sales_b')}
    original='加载两附件将其命名为sales_a；将其命名为sales_b；分别交付amount同币合计，不合并金额。'
    if fault=='count':original=original.replace('两附件','三附件')
    if fault=='leading_zero':original=original.replace('两附件','02附件')
    if fault=='duplicate':original=original.replace('将其命名为sales_b','将其命名为sales_a')
    if fault=='foreign_alias':original=original.replace('将其命名为sales_b','将其命名为other')
    if fault=='conditional':original='如果'+original
    if fault=='quoted':original='原文“'+original+'”'
    if fault=='negative':original='不要'+original
    if fault=='standby':original+='sales_b.csv仅供备用，不要读取或加载sales_b.csv。'
    root={'original_text':original,'request_upload_sources':uploads}
    if fault!='standby':assert not _declared_upload_set(original,uploads)
    assert not upload_input_requested(root,'sales_b','load_data','sales_b')


@pytest.mark.parametrize('declaration', [
    '加载2.0份附件将其命名为sales_a；将其命名为sales_b',
    '加载两附件将其命名为sales_a',
    '加载两附件将其命名为sales_a；将其命名为sales_b；将其命名为',
    '加载两附件将其命名为sales_a；将其命名为sales_b；将其命名为other',
])
def test_invalid_explicit_upload_set_cannot_use_footer_collective_fallback(declaration):
    from data_agent.agent.request_context import _upload_reference_lines
    from data_agent.agent.request_requirements import (
        _declared_upload_set, original_analysis_clauses, upload_input_requested)

    uploads = {name:{'filename':name + '.csv'} for name in ('sales_a', 'sales_b')}
    original = declaration + '；交付各表amount合计。'
    root = {'original_text':original + '\n' + '\n'.join(sorted(_upload_reference_lines(uploads))),
            'request_upload_sources':uploads}
    assert _declared_upload_set(original, uploads) is False
    assert all(original_analysis_clauses(root, name) == [] for name in uploads)
    assert all(not upload_input_requested(root, name, 'load_data', name) for name in uploads)


def test_absent_upload_declaration_keeps_annotation_only_collective_binding():
    from data_agent.agent.request_context import _upload_reference_lines
    from data_agent.agent.request_requirements import _declared_upload_set, original_analysis_clauses

    uploads = {name:{'filename':name + '.csv'} for name in ('sales_a', 'sales_b')}
    original = '交付各表amount合计。'
    root = {'original_text':original + '\n' + '\n'.join(sorted(_upload_reference_lines(uploads))),
            'request_upload_sources':uploads}
    assert _declared_upload_set(original, uploads) is None
    assert original_analysis_clauses(root, 'sales_b') == [original]
    assert _declared_upload_set('加载这些附件将其命名为sales_a。', uploads) is None
