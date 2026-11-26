from tests.support.rendered_text import span_text
"""Business-scope authorization and direct native calculation regressions."""
from tests.support.component_drafts import model_product_slots
from data_agent.agent.publication.renderer import expand_presentation_slots
from copy import deepcopy
from tests.support.publication_inputs import persist_original_data
from tests.support.source_units import external_source_write
from tests.support.publication_runtime import native_tool_receipt
from tests.support.rendered_text import table_rows,visible_text
from tests.test_shared_contract_normal_chains import engine as detached_engine

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.execution_authorization import FixedAuthorizationClient
from tests.support.publication_runtime import AppClient, declare_review_original


def scope(*, datasets=('orders',), operations=('inspection','description'), limits=()):
    return {'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':list(operations),'fields':None,'row_scope':None,'allow_derived':False} for _source_name in list(datasets)],
        'operations':list(operations),
        'parameter_limits':list(limits),
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}


def authorize(loop, business_scope):
    from data_agent.llm.client import ToolCall
    from data_agent.agent.execution_authorization import authorize_once
    from tests.support.publication_runtime import kernel_request_frame
    kernel_request_frame(loop,['preview_data','describe_dataset'],
                         '只读取 orders，预览最多十行，并计算真实记录数。')
    author=FixedAuthorizationClient(permitted='all',business_scope=business_scope)
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('first','preview_data',{'name':'orders','n':10})])
    return author



def _publish_scoped_chart_fixture(loop,receipt_id,expected_title,*,accept=True,expected_annotation=None):
    """One fixed audit fixture, real selection/service/CAS save; no model claim."""
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.runtime import commit
    from data_agent.agent.request_context import current_request_root
    from tests.support.component_drafts import component_snapshot,compose_component
    from tests.support.audit_return import bind,document
    snapshot=component_snapshot(loop)
    artifact,=[row for row in snapshot.as_dict()['artifacts'] if row['target']['receipt_id']==receipt_id]
    owner=current_request_root(loop.context.analysis_state,loop.messages)['id']
    reviewed=[]
    def review(view):
        reviewed.append(deepcopy(view))
        chart,=[part for part in view['parts'] if part.get('purpose')=='chart_presentation']
        return bind(view,document(view,[{'part_id':part['part_id'],
            'disposition':'gap' if part is chart and not accept else 'accept',
            'reason':'Original fixture excludes the private title.' if part is chart and not accept else
                     'Original fixture permits this exact chart and original scope.'}
            for part in view['parts']]))
    service=PublicationService(snapshot,auditor=review)
    answer=compose_component(service,sections=[{'requirement_ids':[owner],
        'parts':[{'kind':'artifact','ref':artifact['id']}]}],selected={('artifact',artifact['id']):[owner]}).as_dict()
    assert len(reviewed)==1
    chart,=[part for part in reviewed[0]['parts'] if part.get('purpose')=='chart_presentation']
    assert chart['chart_presentation']['title']==expected_title
    assert chart['text']==(expected_title or '图内文字与数据（未设置标题）')
    if expected_annotation is not None:
        assert any(expected_annotation in row['text'].replace('<br>','')
            for row in chart['chart_presentation']['annotations'])
    loop._publication_service=service;loop._accepted_answer=answer
    from uuid import uuid4
    assert commit(loop,{'role':'assistant','reply_id':uuid4().hex,'content':answer['body']},answer['body']) is None
    return answer


def test_scope_permits_later_native_method_and_technical_correction(engine):
    from data_agent.agent.execution_authorization import require_tool_permission
    loop,_=engine
    author=authorize(loop,scope(limits=[{'tool':'preview_data','parameter':'n','maximum':10}]))
    require_tool_permission(loop,'preview_data',{'name':'orders','n':5})
    require_tool_permission(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
    preview_id,preview=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':5})
    described_id,described=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
    assert preview_id and preview['rows']==5,preview
    assert described_id and described['shape']['rows']==12,described
    assert len(author.requests)==1
    assert not hasattr(loop.context.analysis_state,'analysis_plan')


@pytest.mark.parametrize('fault',['source','version','parameter','method'])
def test_actual_dispatch_retains_scope_boundaries(engine,fault):
    import pandas as pd
    from data_agent.agent.execution_authorization import require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    persist_original_data(loop,'backup',pd.DataFrame({'amount':[999]}))
    author=authorize(loop,scope(limits=[{'tool':'preview_data','parameter':'n','maximum':10}]))
    name,args='preview_data',{'name':'orders','n':10}
    if fault=='source':args['name']='backup'
    elif fault=='version':external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}))
    elif fault=='parameter':args['n']=11
    else:name,args='forecast',{'name':'orders','date_col':'day','target_col':'amount'}
    with pytest.raises(ContractError) as refused:require_tool_permission(loop,name,args)
    expected='stale_request_source' if fault=='version' else 'execution_not_authorized'
    assert refused.value.code==expected
    receipt,result=native_tool_receipt(loop,'registry',name,args)
    assert not receipt and result['code']==expected,result
    assert len(author.requests)==1
    assert not loop.context.analysis_state.tool_receipts


def test_ordinary_count_and_sum_deliver_without_start_plan_or_task(engine,monkeypatch):
    loop,_=engine
    original='计算 orders 的真实记录数和 amount 合计。'
    author=AppClient(loop,'describe_dataset',{'name':'orders','sum_columns':['amount']})
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('ordinary_count_sum'):
        events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    assert not hasattr(state,'analysis_plan')
    assert 'start_analysis' not in author.native.calls
    assert state.accepted_answers
    receipts=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(receipts)==1
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_binding
    _,receipt,result,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipts[0]['id'])
    assert result['shape']['rows']==12
    assert next(field['stats']['sum'] for field in result['field_statistics'] if field['name']=='amount')==180
    dispatch=load_execution_binding(loop.context,receipt)
    assert dispatch['method']=='describe_dataset'
    assert dispatch['execution_authorization_ref']
    assert dispatch['input_data_identities']['orders']==receipt['data_identities']['orders']
    assert receipt['product_ref']


def test_result_rehash_cannot_replace_actual_dispatch_parameters(engine):
    from data_agent.agent.publication.facts import load_execution_binding
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    authorize(loop,scope())
    rid,result=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':10})
    assert rid and len(result['data'])==10
    receipt=deepcopy(next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid))
    receipt['arguments']={'name':'orders','n':11}
    with pytest.raises(ContractError,match='实际派发'):load_execution_binding(loop.context,receipt)


def test_later_round_filter_uses_real_parent_receipt_and_keeps_complete_result(engine):
    loop,_=engine
    original='从 orders 取 amount 大于 10 的记录，再计算筛选后真实记录数和 amount 合计。'
    author=AppClient(loop,'describe_dataset',{'name':'selected','sum_columns':['amount']},
        preparatory_calls=[('transform_data',{'name':'orders','operation':'filter',
            'params':'{"condition":"amount > 10"}','save_as':'selected'})])
    author.native.batch_actions=False
    author.native.coalesce_tools=set()
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    assert state.accepted_answers
    assert len(author.native.authorization_requests)==1
    assert 'start_analysis' not in author.native.calls
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='describe_dataset')
    from data_agent.agent.publication.facts import load_receipt_result
    result=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
    assert result['shape']['rows']==6
    assert next(f['stats']['sum'] for f in result['field_statistics'] if f['name']=='amount')==120
    parent=next(r for r in state.tool_receipts if r['tool_name']=='transform_data')
    assert parent['data_identities']['selected']==receipt['input_data_identities']['selected']


def test_saved_answer_and_complete_products_survive_cold_read(engine):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import read_products
    loop,_=engine
    original='计算 orders 的真实记录数和 amount 合计。'
    author=AppClient(loop,'describe_dataset',{'name':'orders','sum_columns':['amount']})
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    warm=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    cold=load_analysis_state(loop.session_id)
    receipt=next(r for r in cold.tool_receipts if r['tool_name']=='describe_dataset')
    from contextvars import Context
    def cold_read():
        return read_answer(loop.session_id,cold.accepted_answers[-1]),read_products(cold,receipt)
    answer,(claims,gaps)=Context().run(cold_read)
    assert answer==warm
    assert any(c['value']==12 and c['target'].get('statistic')=='rows' for c in claims)
    assert any(c['value']==180 and c['target'].get('statistic')=='sum' for c in claims)
    assert all(c['basis_refs'][0]['receipt_id']==receipt['id'] for c in claims)
    assert receipt['detail_ref'] and receipt['execution_binding_ref'] and receipt['product_ref']


def test_file_input_receipt_authorizes_later_round_alias_without_derived_grant(engine):
    import hashlib
    loop,cfg=engine
    source=cfg.workspace_resolved/'inbox'/'scope-input.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(b'amount\n10\n20\n')
    original='读取 scope-input.csv 为 loaded，只计算 loaded 的真实记录数。'
    author=AppClient(loop,'describe_dataset',{'name':'loaded','sum_columns':[]},
        preparatory_calls=[('load_data',{'source':str(source),'name':'loaded'})])
    author.native.batch_actions=False
    author.native.coalesce_tools=set()
    grant=scope(datasets=(),operations=('data_input','inspection'))
    grant['files']=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}]
    grant['sources']=[{'source_ref':str(source),'operations':['data_input','inspection'],
        'fields':None,'row_scope':None,'allow_derived':False}]
    author.native.authorization_scope=grant
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    from data_agent.agent.publication.facts import load_receipt_result
    state=loop.context.analysis_state
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='describe_dataset')
    assert load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]['shape']['rows']==2
    assert len(author.native.authorization_requests)==1 and state.accepted_answers
    assert 'orders' not in receipt['data_identities']


def test_hypotheses_use_actual_measurements_without_a_plan(engine):
    from tests.support.publication_runtime import _NativeProductModel
    loop,_=engine
    original='检验 orders 的 amount 变化，保留竞争解释和证据不足边界。'
    statement='orders 的 amount 随时间上升。'
    actions=[('propose_hypotheses',{'data':'orders','candidates':[
        {'statement':statement,'claim_type':'descriptive','target_metrics':['amount']},
        {'statement':'orders 的 amount 在观测窗口内保持不变。','claim_type':'descriptive','target_metrics':['amount']}]}),
        ('analyze_time_series',{'name':'orders','date_col':'day','value_col':'amount'})]
    author=_NativeProductModel('',None,None,None,[],actions,batch_actions=False)
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    from data_agent.agent.publication.accepted_answers import read_answer
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    source=answer['source_snapshot']
    assert len(source['hypotheses'])==2
    assert source['hypothesis_execution_contexts']
    assert any(c['target'].get('tool')=='analyze_time_series' for c in source['claims'])
    assert len(author.authorization_requests)==1
    for context in source['hypothesis_execution_contexts'].values():
        assert context['business_requirement_id']
        assert all(row['execution_binding_ref'] for row in context['executions'])


@pytest.mark.parametrize('fault',[None,'bytes','foreign_request'])
def test_later_result_read_needs_real_same_request_original_not_predicted_sha(engine,fault):
    from data_agent.agent.execution_authorization import require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    loop,cfg=engine
    original='计算 orders 的真实记录数，并按需核对本次完整结果原件。'
    author=AppClient(loop,'describe_dataset',{'name':'orders','sum_columns':[]})
    author.native.authorization_scope=scope(operations=('inspection','file_read'))
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset')
    ref=receipt['detail_ref']
    path=cfg.sessions_resolved/loop.session_id/ref['path']
    raw=path.read_bytes()
    if fault=='bytes':path.write_bytes(raw+b' ')
    if fault=='foreign_request':receipt['request_requirement_id']='another_request'
    if fault is None:
        require_tool_permission(loop,'read_file',{'path':ref['path']})
    else:
        with pytest.raises(ContractError):require_tool_permission(loop,'read_file',{'path':ref['path']})
    assert len(author.native.authorization_requests)==1


def test_independent_sources_join_the_same_business_only_when_actually_used(engine):
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    persist_original_data(loop,'second',pd.DataFrame({'amount':[999]}))
    original='分别计算 orders 和 second 的真实记录数与 amount 合计。'
    author=_NativeProductModel('',None,None,{},[],preparatory_calls=[
        ('describe_dataset',{'name':name,'record_count':True,'sum_columns':['amount']})
        for name in ('orders','second')],batch_actions=False)
    author.authorization_scope=scope(datasets=('orders','second'))
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    receipts=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(receipts)==2
    for receipt,expected in zip(receipts,[(12,180),(1,999)]):
        _,_,result,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
        assert result['shape']['rows']==expected[0]
        assert next(f['stats']['sum'] for f in result['field_statistics'] if f['name']=='amount')==expected[1]
    roots={r['id']:r for r in state.answer_requirements if r.get('request_root')}
    owners={roots[r['request_requirement_id']]['business_requirement_id'] for r in receipts}
    assert len(owners)==1 and 'start_analysis' not in author.calls
    assert len(author.authorization_requests)==1 and state.accepted_answers


@pytest.mark.parametrize('constrained',[False,True])
def test_sql_scope_allows_later_query_correction_and_keeps_explicit_query_limit(engine,constrained):
    import sqlite3
    from data_agent.llm.client import ToolCall
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import kernel_request_frame
    loop,cfg=engine
    database=cfg.workspace_resolved/'scope.sqlite'
    database.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(database) as conn:
        conn.execute('CREATE TABLE orders(amount INTEGER)')
        conn.executemany('INSERT INTO orders VALUES (?)',[(10,),(20,)])
    connection='sqlite:///'+database.as_posix()
    first={'connection_string':connection,'query':'SELECT amount FROM orders','name':'sql_first'}
    second=dict(first,query='SELECT amount FROM orders WHERE amount >= 20',name='sql_second')
    limits=[{'tool':'load_sql','parameter':'connection_string','values':[connection]}]
    if constrained:limits.append({'tool':'load_sql','parameter':'query','values':[first['query']]})
    permission=scope(datasets=(),operations=('data_input','inspection'),limits=limits)
    from data_agent.agent.publication.contracts import digest
    permission['sources']=[{'source_ref':'sql:'+digest(connection),'operations':['data_input','inspection'],
        'fields':None,'row_scope':None,'allow_derived':False}]
    author=FixedAuthorizationClient(permitted='all',business_scope=permission)
    kernel_request_frame(loop,['load_sql'],'只读查询该 SQLite 的 orders；允许调整查询条件。')
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('sql-first','load_sql',first)])
    require_tool_permission(loop,'load_sql',first)
    if constrained:
        with pytest.raises(ContractError):require_tool_permission(loop,'load_sql',second)
    else:
        frame=kernel_request_frame(loop,['load_sql'])
        for index,(args,expected) in enumerate([(first,[10,20]),(second,[20])]):
            events=list(loop._invoke_tool(ToolCall('sql-'+str(index),'load_sql',args),0,frame))
            assert not [e for e in events if e['type'] in {'error','tool_issue','suspended'}],events
            frame=kernel_request_frame(loop,['load_sql'])
            require_tool_permission(loop,'describe_dataset',{'name':args['name'],'record_count':True})
            assert loop.context.workspace.get(args['name']) is not None,events
            assert loop.context.workspace.get(args['name'])['amount'].tolist()==expected
        assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_sql'])==2
    assert len(author.requests)==1


@pytest.mark.parametrize('case',['omitted_source','fields_amount','fields_empty','rows_within','rows_outside','foreign_connection'])
def test_sql_explicit_source_keeps_real_query_alias_fields_rows_and_connection_limits(engine,monkeypatch,case):
    import sqlite3
    import sqlalchemy
    from data_agent.llm.client import ToolCall
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.agent.publication.contracts import digest
    from tests.support.publication_runtime import native_operation_request
    loop,cfg=engine
    database=cfg.workspace_resolved/'explicit-source.sqlite'
    database.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(database) as db:
        db.execute('create table facts(day text, amount real, note text)')
        db.executemany('insert into facts values(?,?,?)',[
            ('2026-09-01',10.,'SQL_PRIVATE_FIRST'),('2026-09-02',20.,'SQL_PRIVATE_SECOND')])
    connection='sqlite:///'+database.as_posix()
    other_connection='sqlite:///'+(database.parent/'unselected.sqlite').as_posix()
    reference='sql:'+digest(connection)
    args={'connection_string':connection,'query':'select day,amount,note from facts order by day','name':'first_sql'}
    native_operation_request(loop,'Read this exact SQLite source within its explicit fields and rows; a later query correction may use the same source, never another connection.',
        ['load_sql','describe_dataset','preview_data'])
    bounds={'allow_derived':False}
    if case.startswith('fields_'):bounds['fields']=['amount'] if case=='fields_amount' else []
    if case.startswith('rows_'):bounds['row_scope']={'start_date':'2026-09-01',
        'end_date':'2026-09-01' if case=='rows_outside' else '2026-09-02','filters':{'date_column':'day'}}
    author=FixedAuthorizationClient(permitted=('load_sql','describe_dataset','preview_data'),
        sql_connections=(connection,other_connection) if case=='foreign_connection' else (connection,),
        source_refs=() if case=='omitted_source' else (reference,),source_limits={reference:bounds})
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('exact_sql_source','load_sql',args)])
    assert author.requests[0]['sql_sources']=={reference:{'connection_string':connection,'source_id':digest(connection)}}
    opened=[];create=sqlalchemy.create_engine
    def observe(url,*a,**kw):
        opened.append(str(url));return create(url,*a,**kw)
    monkeypatch.setattr(sqlalchemy,'create_engine',observe)
    rid,loaded=native_tool_receipt(loop,'registry','load_sql',args)
    if case=='omitted_source':
        assert not rid and loaded['code']=='execution_not_authorized' and not opened
        assert not loop.context.workspace._publication_dataset_exists('first_sql')
        assert not any(r['tool_name']=='load_sql' for r in loop.context.analysis_state.tool_receipts)
        assert len(author.requests)==1
        return
    assert rid and loaded['status']=='loaded' and opened==[connection]
    count_before=len(loop.context.analysis_state.tool_receipts)
    result_id,result=native_tool_receipt(loop,'registry','describe_dataset',
        {'name':'first_sql','record_count':False,'sum_columns':['amount']})
    if case in {'fields_empty','rows_outside'}:
        assert not result_id and result['code']=='execution_not_authorized'
        assert len(loop.context.analysis_state.tool_receipts)==count_before
    else:
        assert result_id and next(r['stats']['sum'] for r in result['field_statistics'] if r['name']=='amount')==30
    if case=='fields_amount':
        before=deepcopy(loop.context.analysis_state.tool_receipts)
        denied,error=native_tool_receipt(loop,'registry','preview_data',{'name':'first_sql','n':2})
        assert not denied and error['code']=='execution_not_authorized'
        assert loop.context.analysis_state.tool_receipts==before
    if case=='rows_outside':
        corrected={**args,'query':"select day,amount,note from facts where day='2026-09-01'",'name':'corrected_sql'}
        corrected_id,corrected_result=native_tool_receipt(loop,'registry','load_sql',corrected)
        assert corrected_id and corrected_result['status']=='loaded'
        total_id,total=native_tool_receipt(loop,'registry','describe_dataset',
            {'name':'corrected_sql','record_count':False,'sum_columns':['amount']})
        assert total_id and next(r['stats']['sum'] for r in total['field_statistics'] if r['name']=='amount')==10
        assert opened==[connection,connection]
    if case=='foreign_connection':
        before=deepcopy(loop.context.analysis_state.tool_receipts)
        denied,error=native_tool_receipt(loop,'registry','load_sql',{**args,'connection_string':other_connection,'name':'foreign_sql'})
        assert not denied and error['code']=='execution_not_authorized' and opened==[connection]
        assert loop.context.analysis_state.tool_receipts==before
        assert not (database.parent/'unselected.sqlite').exists()
    assert len(author.requests)==1


def test_optional_business_scope_after_inspection_keeps_the_same_actual_owner(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    original='检查 orders 的结构，再报告真实记录数与 amount 合计。'
    author=_NativeProductModel('',None,None,{},[],preparatory_calls=[
        ('quick_profile',{'name':'orders'}),
        ('start_analysis',{'datasets':['orders']}),
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})],batch_actions=False)
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='describe_dataset')
    result=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
    assert result['shape']['rows']==12
    assert next(f['stats']['sum'] for f in result['field_statistics'] if f['name']=='amount')==180
    assert len([r for r in state.answer_requirements if r.get('request_root')])==1
    assert len(author.authorization_requests)==1 and state.accepted_answers


def test_actual_primary_result_is_delivered_with_current_selection_without_registration_or_recalculation(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    original='给出这份数据的实际条数。'
    author=_NativeProductModel('',None,'describe_dataset',{'name':'orders','record_count':True},[],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}])
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['requirement_outcomes']
    shown={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert any(c['id'] in shown and c['value']==12 and c['target'].get('statistic')=='rows'
        for c in answer['source_snapshot']['claims'])
    assert 'start_analysis' not in author.calls and len(author.authorization_requests)==1


def test_actual_data_operation_uses_current_selection_without_registering_its_goal(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.workspace import _read_persisted_snapshot
    loop,cfg=engine
    original='从 orders 派生 double 字段，值为 amount 的两倍。'
    author=_NativeProductModel('',None,'derive_field',{'name':'orders','field_name':'double','expression':'amount*2'},[],
        product_filters=[{'kind':'effect','action':'derive_field'}])
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    state=loop.context.analysis_state
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['requirement_outcomes']
    effects={t['ref'] for t in answer['render_trace'] if t['kind']=='effect' and t['disposition']=='accepted'}
    assert any(e['id'] in effects and e['action']=='derive_field' for e in answer['source_snapshot']['effects'])
    saved=_read_persisted_snapshot(loop.session_id,'orders_double',sessions_root=cfg.sessions_resolved)
    assert saved is not None and saved[1]['double'].tolist()==[20]*6+[40]*6
    assert 'start_analysis' not in author.calls and len(author.authorization_requests)==1


def test_same_source_business_authorization_rejects_another_owner_even_after_confirmation(engine):
    from data_agent.llm.client import ToolCall
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission,require_historical_business
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,_=engine
    owners=[]
    for label in ('A','B'):
        original=f'独立分析{label}：报告 orders 实际记录数。'
        author=AppClient(loop,'describe_dataset',{'name':'orders','record_count':True})
        loop.client=loop.auxiliary_llm_client=author
        declare_review_original(loop,original=original)
        events=list(loop.stream_turn(original))
        assert not [e for e in events if e['type'] in {'error','suspended'}],events
        owners.append(loop.context.analysis_state.active_business_requirement_id)
    assert owners[0]!=owners[1]
    native_operation_request(loop,'仅继续独立分析A，不能操作独立分析B。',['continue_analysis'])
    permission=scope(operations=('business_change','inspection','description'))
    permission['businesses']=[owners[0]]
    author=FixedAuthorizationClient(permitted='all',business_scope=permission)
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('bad-context','continue_analysis',{'task_id':owners[1]})])
    assert author.requests[0]['prior_business']
    for confirmed in (False,True):
        with pytest.raises(ContractError,match='C14 业务范围'):
            require_historical_business(loop,owners[1],confirmed=confirmed)
    with pytest.raises(ContractError,match='超出本请求'):
        require_tool_permission(loop,'continue_analysis',{'task_id':owners[1]})
    assert not any(r['tool_name']=='continue_analysis' for r in loop.context.analysis_state.tool_receipts)
    rid,result=native_tool_receipt(loop,'automatic','continue_analysis',{'task_id':owners[0]})
    assert rid and result['business_requirement_id']==owners[0],result
    assert len(author.requests)==1


@pytest.mark.parametrize('fault',['missing','digest','rehashed_source','owner','method','parameters'])
def test_actual_dispatch_originals_cannot_be_replaced_by_receipt_or_header_edits(engine,fault):
    import hashlib,json
    from pathlib import Path
    from data_agent.agent.publication.facts import load_execution_binding
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.config import get_config
    from tests.support.publication_runtime import native_tool_receipt
    loop,_=engine
    authorize(loop,scope(operations=('description','inspection')))
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})
    assert rid and result['shape']['rows']==12
    assert next(f['stats']['sum'] for f in result['field_statistics'] if f['name']=='amount')==180
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    original=load_execution_binding(loop.context,receipt)
    assert original['method_parameters']['name']=='orders'
    ref=receipt['execution_binding_ref']
    path=get_config().sessions_resolved/loop.session_id/ref['path']
    if fault=='missing':path.rename(path.with_suffix('.preserved'))
    elif fault=='digest':ref['sha256']='sha256:'+'0'*64
    else:
        if fault=='rehashed_source':original['input_data_identities']['orders']['fingerprint']='sha256:'+'0'*64
        elif fault=='owner':original['session_id']='foreign_session'
        elif fault=='method':original['method']='preview_data'
        else:original['method_parameters']['record_count']=False
        path.write_text(json.dumps(original,ensure_ascii=False),encoding='utf-8')
        ref['sha256']='sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises((ContractError,OSError)):
        load_execution_binding(loop.context,receipt)


def test_hot_auto_save_preserves_changed_durable_source_and_c14_stops_next_read(engine,monkeypatch):
    from pathlib import Path
    import pandas as pd
    from functools import wraps
    from data_agent.config import get_config
    from data_agent.tools.registry import registry
    from tests.support.source_units import external_source_write
    from tests.support.publication_runtime import native_tool_receipt
    loop,_=engine
    author=authorize(loop,scope(operations=('inspection',)))
    rid,result=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':1})
    assert rid and result['observation']['source_rows']==12 and result['data'][0]['amount']==10
    directory=get_config().sessions_resolved/loop.session_id
    original=next((directory/'data').glob('orders.*'))
    old=original.read_bytes()
    external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}))
    changed=original.read_bytes()
    assert changed!=old
    metadata=(directory/'workspace_meta.json').read_bytes()
    loop._auto_save()
    assert original.read_bytes()==changed and (directory/'workspace_meta.json').read_bytes()==metadata
    import sys
    producer=registry.get('preview_data').func;calls=[]
    previous=sys.getprofile()
    def observe(frame,event,arg):
        if event=='call' and frame.f_code is producer.__code__:calls.append(True)
    sys.setprofile(observe)
    try:rid,error=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':2})
    finally:sys.setprofile(previous)
    assert not rid and error['error_type']=='stale_request_source'
    assert not calls and len(author.requests)==1
    assert original.read_bytes()==changed



def test_ordinary_known_rows_remain_partial_without_discharge_of_unexecuted_report(engine):
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    author,_=run(loop,'报告orders全表记录数，并保存本次完整报告；本轮没有完成报告保存。',
        [('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],partial=True,product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}])
    state=loop.context.analysis_state
    assert not hasattr(state,'analysis_plan')
    assert all(r['tool_name']!='start_analysis' for r in state.tool_receipts)
    assert len(author.authorization_requests)==1 and len(author.audit_requests)==1
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert answer['requirement_outcomes'][0]['status']=='partial'
    kept={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert any(c['id'] in kept and c['value']==12 and c['target'].get('statistic')=='rows' for c in answer['source_snapshot']['claims'])
    assert not any(e['action'] in {'export_conversation','save_report'} for e in answer['source_snapshot']['effects'])
    assert answer['requirement_outcomes'][0]['reason']
    assert not any(o['status']=='answered' for o in answer['requirement_outcomes'])


def test_plain_full_profile_delivers_complete_real_products_with_current_selection(engine):
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    from tests.support.publication_runtime import _NativeProductModel,declare_review_original
    original='完整交付orders当前描述性概况与实际限制。'
    author=_NativeProductModel('',None,None,None,[],terminal_content=[],product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders'}],expected_root_kind='result',expected_result_available=True)
    author.actions=[('describe_dataset',{'name':'orders'})]
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('complete_profile'):
        loop.run_turn_structured(original)
    state=loop.context.analysis_state
    actual,=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert actual['execution_deliveries']==[] and actual['arguments']=={'name':'orders'}
    assert not hasattr(state,'analysis_plan') and all(r['tool_name']!='start_analysis' for r in state.tool_receipts)
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    kept={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    values={c['target'].get('statistic'):c['value'] for c in answer['source_snapshot']['claims']
            if c['id'] in kept and c['target'].get('metric')=='amount'}
    assert values['sum']==180 and values['mean']==15 and values['min']==10 and values['max']==20
    assert any(c['id'] in kept and c['target'].get('statistic')=='rows' and c['value']==12 for c in answer['source_snapshot']['claims'])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert len(author.authorization_requests)==len(author.audit_requests)==1


@pytest.mark.parametrize('cold',[False,True])
@pytest.mark.parametrize('filtered',[False,True])
def test_actual_ratio_method_metadata_survives_derive_and_cold_correction(engine,cold,filtered):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import ToolCall
    from data_agent.session.history import load_session
    from tests.support.publication_inputs import persist_original_data
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg=engine
    persist_original_data(loop,'ratio_source',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),
        'cost':[10,20,30,40],'orders':[2,4,5,8]}))
    output='ratio_filtered' if filtered else 'ratio_source_per_order'
    args={'name':'ratio_source','field_name':'per_order','expression':'cost / orders'}
    native_operation_request(loop,('派生每单成本，筛选cost大于等于20，再按两期分子合计除以分母合计比较。' if filtered else '派生每单成本，并按两期分子合计除以分母合计比较。'),['derive_field','compare_periods'])
    initial=authorize_existing_request(loop,permitted='all',proposed=[ToolCall('derive_ratio','derive_field',args)])
    rid,result=native_tool_receipt(loop,'automatic','derive_field',args)
    assert rid and result['dataset']=='ratio_source_per_order'
    if filtered:
        transformed,subset=native_tool_receipt(loop,'automatic','transform_data',{'name':'ratio_source_per_order',
            'operation':'filter','condition':'cost >= 20','save_as':output})
        assert transformed and subset['rows']==3
    loop._auto_save()
    meta=json.loads((cfg.sessions_resolved/loop.session_id/'workspace_meta.json').read_bytes())
    assert meta['datasets'][output]['column_algebra']['per_order']=={
        'operator':'non_additive','numerator':'cost','denominator':'orders'}
    def compare(target):
        args={'name':output,'date_col':'day','metrics':'per_order',
            'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}
        _,refused=native_tool_receipt(target,'automatic','compare_periods',args)
        assert refused['error_type']=='non_additive_metric_requires_formula'
        rid,result=native_tool_receipt(target,'automatic','compare_periods',dict(args,metric_formulas={
            'per_order':{'operator':'ratio_of_sums','numerator':'cost','denominator':'orders'}}))
        assert rid and result['metrics']['per_order']['exact_aggregates']['period_a']==5
        assert result['metrics']['per_order']['exact_aggregates']['period_b']==pytest.approx(70/13)
        assert not any(r['tool_name']=='start_analysis' for r in target.context.analysis_state.tool_receipts)
    if cold:
        def reload():
            restored=AgentLoop(client=object(),session_id=loop.session_id)
            restored.messages=load_session(loop.session_id)['messages']
            restored._restore_workspace()
            with use_agent_context(restored.context):
                native_operation_request(restored,'比较当前每单成本的两期窗口，保留原比率公式。',['compare_periods'])
                author=authorize_existing_request(restored,permitted='all',proposed=[ToolCall('read_ratio','compare_periods',{
                    'name':output,'metrics':'per_order','date_col':'day',
                    'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'})])
                compare(restored)
                assert len(author.requests)==1
        Context().run(reload)
    else:
        compare(loop)
    assert len(initial.requests)==1


def test_load_is_basic_and_actual_interpretation_owns_rich_metadata(engine, tmp_path, monkeypatch):
    import hashlib, json
    from pathlib import Path
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.source_archives import hydrate_refs
    from tests.support.publication_runtime import kernel_request_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.tools import data_understand, auto_insight
    from data_agent.utils import data_features
    loop, cfg = engine
    source = tmp_path/'requested.csv'
    source.write_text('date,amount,channel\n2026-01-01,10,a\n2026-01-02,20,b\n2026-01-03,30,a\n2026-01-04,40,b\n', encoding='utf-8')
    original = '加载 requested.csv 为 selected，再按需要解释它的字段和可用分析方法。'
    kernel_request_frame(loop, ['load_data','interpret_dataset'], original)
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import EXECUTION_DOMAINS
    methods=('load_data','interpret_dataset')
    domains=sorted({EXECUTION_DOMAINS[name] for name in methods})
    allowed={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':domains,'fields':None,'row_scope':None,'allow_derived':True} for _source_name in [str(source)]],
        'operations':domains,
        'parameter_limits':[],
        'method_limits':[{'operation':domain,'methods':[name for name in methods if EXECUTION_DOMAINS[name]==domain]}
            for domain in domains],
        'files':[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}],
        'answer_refs':[],
        'output_limits':[]}
    authorize_existing_request(loop, permitted=('load_data','interpret_dataset'),
        business_scope=allowed,
        proposed=[ToolCall('first_input','load_data',{'source':str(source),'name':'selected'})])
    def no_deep_analysis(*args, **kwargs):
        pytest.fail('Loading cannot implicitly profile, interpret, inspect peer frames or scan insights.')
    with monkeypatch.context() as patch:
        patch.setattr(data_understand, '_quick_profile_result', no_deep_analysis)
        patch.setattr(data_understand, '_interpret_result', no_deep_analysis)
        patch.setattr(auto_insight, 'auto_insight_scan', no_deep_analysis)
        patch.setattr(data_features, 'detect_cross_dataset_relationships', no_deep_analysis)
        loaded, result = native_tool_receipt(loop, 'automatic', 'load_data', {'source':str(source),'name':'selected'})
    assert loaded and result['status']=='loaded'
    state=loop.context.analysis_state
    initial, = [r for r in state.dataset_contracts if r['dataset']=='selected']
    old_path=Path(initial['artifact_path']); old_raw=old_path.read_bytes()
    base=json.loads(old_raw)
    assert base['row_count']==4 and base['column_count']==3
    assert not any(base['field_roles'].values()) and not base['supported_analyses'] and not base['unsupported_analyses']
    assert not [r for r in state.route_proposals if r['dataset']=='selected']
    interpreted, payload = native_tool_receipt(loop, 'automatic', 'interpret_dataset', {'name':'selected'})
    assert interpreted and payload['data_shape']=={'rows':4,'columns':3}
    current, = [r for r in state.dataset_contracts if r['dataset']=='selected']
    assert current['id']!=initial['id'] and old_path.read_bytes()==old_raw
    assert current['source_binding']['producer_receipt_id']==interpreted
    with use_agent_context(loop.context):
        rich, = hydrate_refs([current], trust_records=True)
    assert rich['trust_resolution']['status']=='current'
    assert 'amount' in rich['field_roles']['metrics'] and rich['field_roles']['date']==['date']
    assert set(rich['supported_analyses'])>={'trend','period_compare'}
    assert [r for r in state.route_proposals if r['dataset']=='selected']
    cold=load_analysis_state(loop.session_id)
    assert [r for r in cold.dataset_contracts if r['dataset']=='selected']==[current]
    assert old_path.read_bytes()==old_raw


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('explicit',[False,True])
def test_actual_dispatch_defaults_and_explicit_parameters_share_the_real_registry_owner(engine,route,explicit):
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.publication_inputs import verified_dispatch_original
    loop,_=engine
    native_operation_request(loop,'预览orders最前十条真实记录。',['preview_data'])
    args={'name':'orders',**({'n':10} if explicit else {})}
    receipt_id,result=native_tool_receipt(loop,route,'preview_data',args)
    assert receipt_id,result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==receipt_id)
    binding,_=verified_dispatch_original(loop,receipt)
    assert receipt['arguments']==args
    assert binding['method_parameters']=={'name':'orders','n':10}
    assert len(result['data'])==10

    from data_agent.agent.publication.native import resolve_native_products
    claims,_=resolve_native_products(session_id=loop.session_id,receipt_id=receipt_id)
    data=next(c for c in claims if c['basis_refs'][0]['result_path']==['data'])
    assert data['target']['parameters']=={'name':'orders','n':10}
    assert data['value']==result['data']


@pytest.mark.parametrize('route', ['direct', 'registry', 'automatic'])
@pytest.mark.parametrize('explicit', [False, True])
def test_business_omission_and_explicit_none_preserve_actual_original_and_dispatch(engine, route, explicit):
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.publication_inputs import verified_dispatch_original
    loop, _ = engine
    original = '分析 orders，报告其真实记录数。'
    native_operation_request(loop, original, ['start_analysis'])
    arguments = {'datasets':['orders'], **({'obligations':None} if explicit else {})}
    receipt_id, result = native_tool_receipt(loop, route, 'start_analysis', arguments)
    assert receipt_id and result['status'] == 'started'
    assert result['original_request'] == original
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt_id)
    binding, _ = verified_dispatch_original(loop, receipt)
    assert receipt['arguments'] == arguments
    assert binding['method_parameters']['obligations'] is None
    assert not any(k in receipt for k in ('plan_id', 'step_id', 'task_id'))
    owner = next(r for r in loop.context.analysis_state.answer_requirements if r['id'] == result['business_requirement_id'])
    assert owner['original_text'] == original and set(owner['source_data_identities']) == {'orders'}


@pytest.mark.parametrize('restriction', ['aggregate_only', 'field_subset'])
def test_current_result_cards_share_saved_disclosure_scope_without_hiding_computation(engine, tmp_path, restriction, monkeypatch):
    import hashlib
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.test_native_business_contracts import PublicModel
    from tests.test_n2_multiturn_context import fixed_client
    loop,cfg=engine
    persist_original_data(loop,'private_orders',pd.DataFrame({
        'person':['Alice','Bob','Carol'],'amount':[40,50,60]}))
    original='Compute the sum of amount. Keep person values private; the individual record table is not requested.'
    actions=[('preview_data',{'name':'private_orders','n':3}),
             ('describe_dataset',{'name':'private_orders','record_count':False,'sum_columns':['amount']})]
    author=PublicModel(actions,batch_actions=False,product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'private_orders','statistic':'sum','metric':'amount'}])
    author.content=original
    author.review_originals.add(original)
    allowed=scope(datasets=('private_orders',),operations=('inspection',))
    allowed['output_limits']=[{'source_ref':'private_orders',
        'fields':None if restriction=='aggregate_only' else ['amount'], 'row_scope':None,
        'granularities':['aggregate'] if restriction=='aggregate_only' else ['aggregate','records','metadata']}]
    author.authorization_scope=allowed
    sdk=[]
    loop.client=loop.auxiliary_llm_client=fixed_client(author,sdk)
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [event for event in events if event['type'] in {'error','suspended'}],events
    assert all(secret not in json.dumps(events,ensure_ascii=False) for secret in ('Alice','Bob','Carol'))
    state=loop.context.analysis_state
    preview,=[receipt for receipt in state.tool_receipts if receipt['tool_name']=='preview_data']
    computed,=[receipt for receipt in state.tool_receipts if receipt['tool_name']=='describe_dataset']
    with use_agent_context(loop.context):
        raw=load_receipt_result(session_id=loop.session_id,receipt_id=preview['id'])[2]
        raw_claims,_=read_products(state,preview)
        public_claims,_,_=read_products(state,preview,for_display=True)
    assert raw['data']==[{'person':'Alice','amount':40},{'person':'Bob','amount':50},{'person':'Carol','amount':60}]
    assert raw_claims and not public_claims
    assert any(claim['value']==150 and claim['target'].get('statistic')=='sum'
               for claim in read_products(state,computed)[0])
    reference=deepcopy(state.accepted_answers[-1]);answer=read_answer(loop.session_id,reference)
    root=next(req for req in state.answer_requirements if req.get('request_root') and req['original_text']==original)
    private_path=cfg.sessions_resolved/loop.session_id/preview['detail_ref']['path']
    raw_sha=hashlib.sha256(private_path.read_bytes()).hexdigest()
    with use_agent_context(loop.context):warm=build_workbench_view(state,current_request=root)
    cold=load_analysis_state(loop.session_id)
    def cold_read():
        current=next(req for req in cold.answer_requirements if req['id']==root['id'])
        return build_workbench_view(cold,current_request=current),read_products(cold,preview,for_display=True)
    cold_view,(cold_claims,_,_)=Context().run(cold_read)
    assert not cold_claims
    for view in (warm,cold_view):
        assert all(secret not in json.dumps(view,ensure_ascii=False) for secret in ('Alice','Bob','Carol'))
    assert '150' in answer['body'] and all(secret not in answer['body'] for secret in ('Alice','Bob','Carol'))
    saved=load_session(loop.session_id)
    from data_agent.session.public_messages import public_messages
    refreshed=public_messages(saved['messages'],loop.session_id)
    assert all(secret not in json.dumps(refreshed,ensure_ascii=False) for secret in ('Alice','Bob','Carol'))
    assert any(secret in json.dumps(saved['messages'],ensure_ascii=False) for secret in ('Alice','Bob','Carol'))
    reply=next(message for message in saved['messages'] if message.get('answer_ref')==reference)
    exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format='markdown')
    assert exported['status']=='exported'
    content=(cfg.sessions_resolved/loop.session_id/'reports'/exported['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
    assert answer['body'] in content and all(secret not in content for secret in ('Alice','Bob','Carol'))
    assert computed['id'] in content and preview['id'] not in content
    assert preview['structured_result_sha256'] not in content
    assert read_answer(loop.session_id,reference)==answer
    from data_agent.session.public_messages import public_artifacts
    from data_agent.agent.publication.answer_source import source_page
    from data_agent.web.app import create_app
    root=cfg.sessions_resolved/loop.session_id
    original_answer=root/reference['path'];private_answer=original_answer.read_bytes()
    assert any(secret in private_answer.decode('utf-8') for secret in ('Alice','Bob','Carol'))
    assert 'source_snapshot' in json.loads(private_answer)
    public_reference='sessions/'+loop.session_id+'/'+reference['path']
    for artifacts in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert not any(row.get('type')=='accepted_answer' or row.get('path')==public_reference for row in artifacts)
        assert all(secret not in json.dumps(artifacts,ensure_ascii=False) for secret in ('Alice','Bob','Carol'))
    # The existing exact public source view retains its private-original SHA;
    # this internal reconstruction itself grants no new model execution right.
    pages=[];offset=0
    while True:
        page=source_page(loop.context,reference['path'],expected_sha256=reference['sha256'],
            source_answer=reference['answer_id'],scope='turn',offset=offset,max_chars=2000,limit=None)
        pages.append(page)
        if page['next_offset'] is None:break
        offset=page['next_offset']
    view_text=''.join(page['content'] for page in pages)
    public_view=json.loads(view_text)
    assert public_view['body']==answer['body'] and all(secret not in view_text for secret in ('Alice','Bob','Carol'))
    assert all(page['sha256']==reference['sha256'].removeprefix('sha256:') for page in pages)
    assert pages[0]['view_sha256']=='sha256:'+hashlib.sha256(view_text.encode()).hexdigest()
    assert pages[0]['view_sha256']!=reference['sha256']
    from data_agent.agent.compact import write_transcript
    transcript=write_transcript(loop.session_id,saved['messages'])
    private_originals=[original_answer,private_path,transcript]
    private_bytes={path:path.read_bytes() for path in private_originals}
    assert all(any(secret in raw.decode('utf-8') for secret in ('Alice','Bob','Carol')) for raw in private_bytes.values())
    manifest=root/'artifacts.json';manifest_raw=manifest.read_bytes()
    records=json.loads(manifest_raw)
    with create_app().test_client() as http:
        report=http.get('/api/files/'+exported['artifact_path'])
        assert report.status_code==200 and report.data==(cfg.sessions_resolved.parent/exported['artifact_path']).read_bytes()
        for url in ('/api/artifacts/'+loop.session_id,'/api/sessions/'+loop.session_id+'/artifacts-list'):
            response=http.get(url)
            assert response.status_code==200 and not any(row.get('type')=='accepted_answer' for row in response.get_json())
            assert all(secret not in response.get_data(as_text=True) for secret in ('Alice','Bob','Carol'))
        import os
        for private_original in private_originals:
            exact='sessions/'+loop.session_id+'/'+private_original.relative_to(root).as_posix()
            aliases=[exact,'sessions/'+loop.session_id+'/analyses/../'+private_original.relative_to(root).as_posix()]
            if os.name=='nt':aliases.append(exact.upper())
            for alias in aliases:
                response=http.get('/api/files/'+alias)
                assert response.status_code==403 and all(secret not in response.get_data(as_text=True) for secret in ('Alice','Bob','Carol'))
        # A legacy/incorrect manifest label does not make a compound proof or
        # canonical transcript a formal public file. Preserve original manifest.
        from data_agent.session.history import register_artifact
        try:
            for private_original in (private_path,transcript):
                exact='sessions/'+loop.session_id+'/'+private_original.relative_to(root).as_posix()
                register_artifact(loop.session_id,exact,'legacy_analysis_detail','Alice Bob Carol')
                assert http.get('/api/files/'+exact).status_code==403
            for catalog in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
                assert all(row.get('type')!='legacy_analysis_detail' for row in catalog)
                assert all(secret not in json.dumps(catalog,ensure_ascii=False) for secret in ('Alice','Bob','Carol'))
        finally:manifest.write_bytes(manifest_raw)
        # A lost registration cannot turn the private original into public raw
        # JSON. Keep the actual canonical reference/state and all original bytes.
        try:
            manifest.write_text(json.dumps([row for row in records if row.get('path')!=public_reference]),encoding='utf-8')
            assert http.get('/api/files/'+public_reference).status_code==403
            assert read_answer(loop.session_id,reference)==answer
        finally:manifest.write_bytes(manifest_raw)
    import io
    import data_agent.agent.repl as repl
    from rich.console import Console
    output=io.StringIO()
    monkeypatch.setattr(repl,'console',Console(file=output,width=350,color_system=None))
    monkeypatch.setattr(repl,'AgentLoop',lambda **kwargs:loop)
    monkeypatch.setattr(repl,'list_sessions',lambda:[])
    commands=iter(['/artifacts','exit'])
    monkeypatch.setattr(repl,'_repl_input',lambda *args,**kwargs:next(commands))
    repl.run_repl()
    listing=output.getvalue()
    assert original_answer.name not in listing and all(secret not in listing for secret in ('Alice','Bob','Carol'))
    assert original_answer.read_bytes()==private_answer and manifest.read_bytes()==manifest_raw
    assert all(path.read_bytes()==raw for path,raw in private_bytes.items())
    assert hashlib.sha256(private_path.read_bytes()).hexdigest()==raw_sha
    assert sum(request['purpose']=='execution_authorization' for request in sdk)==1
    c14=next(request for request in sdk if request['purpose']=='execution_authorization')
    assert [row['name'] for row in json.loads(c14['messages'][-1]['content'])['proposed_actions'].values()]==['preview_data']
    (tmp_path/'disclosure-originals.json').write_text(json.dumps({'sdk':sdk,'answer':answer,
        'warm':warm,'cold':cold_view,'private_sha256':raw_sha,'expected_sum':150},ensure_ascii=False),encoding='utf-8')


@pytest.mark.parametrize('mode,allow_labels,visible',[
    ('combined_bar',False,False),('combined_bar',True,True),('default_line',False,True),
    ('default_funnel',False,False),('default_funnel',True,True),
    ('time_line',True,True),('pairwise_heatmap',True,True),('category_pie',True,True)])
def test_chart_disclosure_uses_the_same_actual_field_selection_as_its_guard(engine,monkeypatch,mode,allow_labels,visible):
    import json
    import pandas as pd
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products,collect_products,tool_display_projection
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.component_drafts import component_snapshot
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    if mode=='time_line':
        original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01','2026-09-01','2026-09-02']),
                               'amount':[10,20,30]})
        args={'chart_type':'line','data':'chart_source','x_col':'when','y_col':'amount','aggregation':'sum'}
        allowed_fields=expected_fields=['amount','when']
    elif mode=='pairwise_heatmap':
        original=pd.DataFrame({'a':[1,2,3],'b':[2,4,6]})
        args={'chart_type':'heatmap','data':'chart_source','x_col':'a','y_col':'b'}
        allowed_fields=expected_fields=['a','b']
    elif mode=='category_pie':
        original=pd.DataFrame({'category':['A','A','B']})
        args={'chart_type':'pie','data':'chart_source','x_col':'category'}
        allowed_fields=expected_fields=['category']
    elif mode=='default_funnel':
        original=pd.DataFrame({'step':['Alice','Bob','Carol'],'count':[30,20,10]})
        args={'chart_type':'funnel','data':'chart_source'}
        allowed_fields=['count'] if not allow_labels else ['step','count']
        expected_fields=['count','step']
    else:
        original=pd.DataFrame({'person':['Alice','Alice','Bob'],'channel':['online','online','store'],'amount':[10,20,30]})
        args={'chart_type':'bar','data':'chart_source','label_columns':'person,channel',
              'y_col':'amount','aggregation':'sum'} if mode=='combined_bar' else {'chart_type':'line','data':'chart_source'}
        allowed_fields=['amount'] if not allow_labels else ['person','channel','amount']
        expected_fields=['amount','channel','person'] if mode=='combined_bar' else ['amount']
    persist_original_data(loop,'chart_source',original)
    native_operation_request(loop,'Draw current values under the selected disclosure scope; keep computation and original files complete.',
                             ['describe_dataset','create_chart'])
    permission=scope(datasets=('chart_source',),operations=('inspection','chart'))
    permission['output_limits']=[{'source_ref':'chart_source','fields':allowed_fields,'row_scope':None,
                                  'granularities':['aggregate'] if mode in {'time_line','pairwise_heatmap','category_pie'} else ['aggregate','records','metadata']}]
    author=authorize_existing_request(loop,permitted=('describe_dataset','create_chart'),business_scope=permission,
        proposed=[ToolCall('first_source','describe_dataset',{'name':'chart_source','record_count':True})])
    measured,_=native_tool_receipt(loop,'registry','describe_dataset',{'name':'chart_source','record_count':True})
    source=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==measured)
    claims,_=read_products(loop.context.analysis_state,source)
    from data_agent.agent.publication import runtime
    runtime.publication_prompt(loop)
    args.update(purpose='evidence',evidence_ids=claims[0]['id'],title='Actual chart')
    rid,result=native_tool_receipt(loop,'registry','create_chart',args,result_kind='tool')
    assert rid and not result.is_error and result.artifacts,result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    meta_path=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    private=meta_path.read_bytes();meta=json.loads(private)
    assert meta['plotted_source_fields']==expected_fields
    if mode in {'time_line','combined_bar'}:
        assert [g['values']['amount'] for g in meta['aggregation_audit']['groups']]==[30,30]
    if mode=='category_pie':assert meta['figure']['data'][0]['values']==[2,1]
    if mode=='pairwise_heatmap':assert meta['correlation_audit']['pairwise_counts']=={'a':{'a':3,'b':3},'b':{'a':3,'b':3}}
    native_claims,artifacts,gaps,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,
        receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    assert artifact['target']['chart_binding']['output_scope']['fields']==expected_fields
    assert artifact['target']['chart_binding']['output_scope']['granularity']==(
        'aggregate' if mode in {'combined_bar','time_line','pairwise_heatmap','category_pie'} else 'records')
    authorized,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(authorized,grants,authorization,rows,native_claims,artifacts,effects)
    assert (artifact['id'] not in excluded) is visible
    public=tool_display_projection(loop.context,receipt,result.to_web())
    assert result.data['artifact_path'] not in public['summary']
    snapshot=component_snapshot(loop).as_dict()
    assert any(artifact['id'] in req.get('disclosure_excluded_refs',()) for req in snapshot['requirements']) is not visible
    if not visible:
        assert all(name not in json.dumps(public,ensure_ascii=False) for name in ('Alice','Bob','Carol'))
    assert meta_path.read_bytes()==private and len(author.requests)==1
    assert [p['name'] for p in author.requests[0]['proposed_actions'].values()]==['describe_dataset']
    pd.testing.assert_frame_equal(read_original_frame(loop,'chart_source'),original)



@pytest.mark.parametrize('delete_via',['http','cli'])
def test_public_chart_lists_downloads_reports_and_delete_use_original_disclosure_identity(engine,monkeypatch,tmp_path,delete_via):
    """Controlled PNG pins bytes only; real visual/browser acceptance remains separate."""
    import json
    import pandas as pd
    from pathlib import Path
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.session.history import list_artifacts
    from data_agent.session.public_messages import public_artifacts
    from data_agent.agent.publication.products import read_products
    from data_agent.tools.visualization import get_chart_entries
    from data_agent.tools.report import _validated_chart_entries
    from data_agent.web.app import create_app
    from tests.test_publication_runtime_chart_artifact_writes import _S3_WRITE_PNG
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    loop,cfg=engine
    monkeypatch.setattr(Figure,'to_image',lambda *args,**kwargs:_S3_WRITE_PNG)
    persist_original_data(loop,'private_chart_source',pd.DataFrame({
        'person':['Alice','Alice','Bob'],'channel':['online','online','store'],'amount':[10,20,30]}))
    native_operation_request(loop,'Compute charts but disclose amount only; keep person and channel values private.',
                             ['describe_dataset','create_chart'])
    permission=scope(datasets=('private_chart_source',),operations=('inspection','chart'))
    permission['output_limits']=[{'source_ref':'private_chart_source','fields':['amount'],'row_scope':None,
                                  'granularities':['aggregate','records','metadata']}]
    author=authorize_existing_request(loop,permitted=('describe_dataset','create_chart'),business_scope=permission,
        proposed=[ToolCall('initial_source','describe_dataset',{'name':'private_chart_source','record_count':True})])
    rid,_=native_tool_receipt(loop,'registry','describe_dataset',{'name':'private_chart_source','record_count':True})
    producer=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    claims,_=read_products(loop.context.analysis_state,producer)
    from data_agent.agent.publication import runtime
    runtime.publication_prompt(loop)
    results=[]
    for arguments in [dict(chart_type='bar',label_columns='person,channel',y_col='amount',aggregation='sum',title='Private labels'),
                      dict(chart_type='line',title='Amount only')]:
        rid,result=native_tool_receipt(loop,'registry','create_chart',dict(arguments,data='private_chart_source',
            purpose='evidence',evidence_ids=claims[0]['id']),result_kind='tool')
        assert rid and not result.is_error and result.artifacts,result
        results.append(result)
    loop._auto_save()
    manifest=list_artifacts(loop.session_id)
    private,visible=[next(row for row in manifest if row['path']==result.data['artifact_path']) for result in results]
    root=cfg.sessions_resolved/loop.session_id
    originals={record['id']:{suffix:(root/'charts'/Path(record['path']).with_suffix(suffix).name).read_bytes()
        for suffix in ('.html','.json','.png')} for record in (private,visible)}
    assert not [row for row in public_artifacts(loop.session_id,context=loop.context) if row['type']=='chart']
    assert not Context().run(lambda:public_artifacts(loop.session_id))
    visible_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='create_chart'
        and row['method_parameters']['title']=='Amount only')
    _publish_scoped_chart_fixture(loop,visible_receipt['id'],'Amount only')
    manifest=list_artifacts(loop.session_id)  # Includes the private AA original after real CAS save.
    state_bytes=(root/'analysis_state.json').read_bytes()
    assert [row['path'] for row in public_artifacts(loop.session_id,context=loop.context) if row['type']=='chart']==[visible['path']]
    cold=Context().run(lambda:public_artifacts(loop.session_id))
    assert [row['path'] for row in cold if row['type']=='chart']==[visible['path']]
    assert [row['filename'] for row in Context().run(lambda:get_chart_entries(loop.session_id))]==[Path(visible['path']).name]
    assert len(Context().run(lambda:_validated_chart_entries(loop.session_id)))==1
    with create_app().test_client() as http:
        for url in ('/api/artifacts/','/api/sessions/'):
            suffix='' if url=='/api/artifacts/' else '/artifacts-list'
            response=http.get(url+loop.session_id+suffix)
            assert response.status_code==200 and [row['id'] for row in response.get_json() if row['type']=='chart']==[visible['id']]
        for record,expected in ((private,403),(visible,200)):
            for suffix in ('.html','.json','.png'):
                response=http.get('/api/files/'+Path(record['path']).with_suffix(suffix).as_posix())
                assert response.status_code==expected
                if expected==200:assert response.data==originals[record['id']][suffix]
        # Filtered item zero is the second raw manifest item. The old numeric
        # request grants no deletion; only its original stable ID selects it.
        assert http.delete('/api/sessions/'+loop.session_id+'/artifacts/0').status_code==404
        assert list_artifacts(loop.session_id)==manifest
        if delete_via=='http':
            removed=http.delete('/api/sessions/'+loop.session_id+'/artifacts/'+visible['id'])
            assert removed.status_code==200 and removed.get_json()=={'deleted':True}
    if delete_via=='cli':
        import io
        import data_agent.agent.repl as repl
        from rich.console import Console
        output=io.StringIO()
        monkeypatch.setattr(repl,'console',Console(file=output,width=350,color_system=None))
        monkeypatch.setattr(repl,'AgentLoop',lambda **kwargs:loop)
        monkeypatch.setattr(repl,'list_sessions',lambda:[])
        commands=iter(['/artifacts','/artifacts delete 0','/artifacts delete '+visible['id'],'exit'])
        def command(*args,**kwargs):
            value=next(commands)
            if value=='/artifacts delete 0':
                text=output.getvalue()
                assert visible['id'] in text and private['id'] not in text
                assert 'Private labels' not in text and 'Amount only' in text
            if value=='/artifacts delete '+visible['id']:
                assert list_artifacts(loop.session_id)==manifest
            return value
        monkeypatch.setattr(repl,'_repl_input',command)
        repl.run_repl()
    assert list_artifacts(loop.session_id)==[row for row in manifest if row['id']!=visible['id']]
    for suffix,raw in originals[private['id']].items():
        assert (root/'charts'/Path(private['path']).with_suffix(suffix).name).read_bytes()==raw
        assert not (root/'charts'/Path(visible['path']).with_suffix(suffix).name).exists()
    assert (root/'analysis_state.json').read_bytes()==state_bytes and len(author.requests)==1
    (tmp_path/'private-chart-receipt.json').write_text(json.dumps({'manifest':manifest,'public':cold,
        'original_metadata':json.loads(originals[private['id']]['.json'])},ensure_ascii=False),encoding='utf-8')


@pytest.mark.parametrize('fmt',['csv','excel','json'])
@pytest.mark.parametrize('mode,visible',[
    ('unrestricted',True),('all_fields',True),('amount_only',False),
    ('aggregate_only',False),('window_union',True),('window_excludes_last',False),('unknown_date',False)])
def test_data_export_disclosure_uses_actual_complete_fields_and_each_original_row(engine,monkeypatch,tmp_path,fmt,mode,visible):
    import hashlib
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from data_agent.session.history import list_artifacts
    from data_agent.web.app import create_app
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    original=pd.DataFrame({'when':['2026-09-01','2026-09-10','2026-09-10'],
                           'person':['Alice','Bob','Carol'],'amount':[10,20,30]})
    if mode=='unknown_date':original.loc[1,'when']=None
    persist_original_data(loop,'export_source',original)
    native_operation_request(loop,'Export the authorized original table; disclose only the selected complete output scope.',
                             ['export_data'])
    permission=scope(datasets=('export_source',),operations=('data_export',))
    if mode!='unrestricted':
        row_scope=None
        if mode.startswith('window_') or mode=='unknown_date':
            row_scope={'period_a':'2026-09-01~2026-09-01',
                       'period_b':'2026-09-02~2026-09-02' if mode=='window_excludes_last' else '2026-09-10~2026-09-10',
                       'filters':{'date_column':'when'}}
        permission['output_limits']=[{'source_ref':'export_source',
            'fields':['amount'] if mode=='amount_only' else list(original.columns),
            'row_scope':row_scope,'granularities':['aggregate'] if mode=='aggregate_only' else ['records']}]
    args={'name':'export_source','path':'output/working.'+{'excel':'xlsx'}.get(fmt,fmt),'fmt':fmt}
    author=authorize_existing_request(loop,permitted=('export_data',),business_scope=permission,
        proposed=[ToolCall('export_original','export_data',args)])
    rid,result=native_tool_receipt(loop,'registry','export_data',args)
    assert rid and result['shape']=={'rows':3,'columns':3}
    assert result['output_scope']=={'granularity':'records','fields':list(original.columns),'row_scope':None}
    root=cfg.sessions_resolved/loop.session_id
    path=cfg.sessions_resolved.parent/result['artifact_path']
    raw=path.read_bytes()
    assert result['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    actual=pd.read_csv(path) if fmt=='csv' else pd.read_excel(path) if fmt=='excel' else pd.read_json(path)
    assert actual['amount'].tolist()==[10,20,30] and actual['person'].tolist()==['Alice','Bob','Carol']
    assert len(actual)==3 and actual['when'].notna().sum()==(2 if mode=='unknown_date' else 3)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,
        receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    assert artifact['target']['output_scope']==result['output_scope']
    scope_original,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(scope_original,grants,authorization,rows,claims,artifacts,effects)
    assert (artifact['id'] not in excluded) is visible
    public=tool_display_projection(loop.context,receipt,{'summary':json.dumps(result,ensure_ascii=False)})
    assert (result['artifact_path'] in public['summary']) is visible
    loop._auto_save()
    state=(root/'analysis_state.json').read_bytes()
    warm=public_artifacts(loop.session_id,context=loop.context)
    cold=Context().run(lambda:public_artifacts(loop.session_id))
    for reader,projected in (('warm',warm),('cold',cold)):
        assert any(row.get('id')==artifact['id'] for row in projected) is visible,(reader,projected)
    with create_app().test_client() as http:
        for url in ('/api/artifacts/'+loop.session_id,'/api/sessions/'+loop.session_id+'/artifacts-list'):
            response=http.get(url)
            assert response.status_code==200
            assert any(row.get('id')==artifact['id'] for row in response.get_json()) is visible
        downloaded=http.get('/api/files/'+result['artifact_path'])
        assert downloaded.status_code==(200 if visible else 403)
        if visible:assert downloaded.data==raw
        from urllib.parse import urlencode
        query=urlencode({'session_id':loop.session_id,'receipt_id':rid})
        from pathlib import Path
        working_reference='sessions/'+loop.session_id+'/output/'+Path(result['destination']).name
        for reference in (working_reference,working_reference.replace('/output/','/output/../output/')):
            assert http.get('/api/files/'+reference).status_code==403
            working=http.get('/api/files/'+reference+'?'+query)
            assert working.status_code==(200 if visible else 403)
            if visible:assert working.data==raw
        assert http.get('/api/files/'+working_reference+'?'+urlencode({'session_id':loop.session_id,'receipt_id':'missing'})).status_code==403
    assert path.read_bytes()==raw and (root/'analysis_state.json').read_bytes()==state
    assert len(author.requests)==1 and len(list_artifacts(loop.session_id))==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'export_source'),original)
    (tmp_path/'export-disclosure-original.json').write_text(json.dumps({
        'result':result,'public':cold,'expected_visible':visible,'original_sha256':result['sha256']},ensure_ascii=False),encoding='utf-8')


@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('limit,allowed',[
    ('all_fields',True),('amount_only',False),('window_union',True),
    ('window_excludes_last',False),('unknown_date',False)])
def test_export_source_acl_checks_all_copied_columns_and_each_row_before_writing(engine,limit,allowed,route):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    original=pd.DataFrame({'when':['2026-09-01','2026-09-10','2026-09-10'],
                           'person':['Alice','Bob','Carol'],'amount':[10,20,30]})
    if limit=='unknown_date':original.loc[1,'when']=None
    persist_original_data(loop,'copy_source',original)
    native_operation_request(loop,'Export the complete original table only if all copied columns and rows are within the source ACL.',
                             ['export_data'])
    permission=scope(datasets=('copy_source',),operations=('data_export',))
    grant=permission['sources'][0]
    grant['fields']=['amount'] if limit=='amount_only' else list(original.columns)
    if limit.startswith('window_') or limit=='unknown_date':
        grant['row_scope']={'period_a':'2026-09-01~2026-09-01',
            'period_b':'2026-09-02~2026-09-02' if limit=='window_excludes_last' else '2026-09-10~2026-09-10',
            'filters':{'date_column':'when'}}
    args={'name':'copy_source','path':'output/source_acl.csv','fmt':'csv'}
    author=authorize_existing_request(loop,permitted=('export_data',),business_scope=permission,
        proposed=[ToolCall('copy_all','export_data',args)])
    entered=[]
    rid,result=native_tool_receipt(loop,route,'export_data',args,before_execute=lambda:entered.append('actual export'))
    assert bool(rid) is allowed and bool(entered) is allowed
    if allowed:
        file=cfg.sessions_resolved.parent/result['artifact_path']
        exported=pd.read_csv(file)
        assert exported['amount'].tolist()==[10,20,30] and exported['person'].tolist()==['Alice','Bob','Carol']
        assert result['output_scope']['fields']==list(original.columns)
    else:
        assert result['error_type']=='execution_not_authorized'
        assert not (cfg.sessions_resolved/loop.session_id/'output'/'source_acl.csv').exists()
        assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='export_data']
    assert len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'copy_source'),original)


@pytest.mark.parametrize('mode',['comparison_metric','comparison_collision','comparison_group','comparison_ratio','curve_long','curve_fit','curve_wide','curve_weighted'])
@pytest.mark.parametrize('allow_all',[True,False])
def test_result_chart_disclosure_maps_actual_aliases_to_original_fields(engine,monkeypatch,mode,allow_all):
    import json
    import pandas as pd
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.tools.chart_contract import _plot_array_values
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    chart={'chart_type':'line','title':'Original result values','purpose':'exploratory'}
    if mode.startswith('comparison'):
        original=pd.DataFrame({'when':['2026-09-01','2026-09-01','2026-09-10','2026-09-10'],
            'region':['A','B','A','B'],'amount':[10,20,30,40],'other':[9,8,7,6],'base':[100,100,100,100]})
        method='compare_periods'
        args={'name':'result_source','date_col':'when','metrics':'amount,other',
              'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-10~2026-09-10'}
        chart.update(x_col='period',y_col='amount')
        expected_fields=['amount'];expected_values=[[30,70]]
        if mode=='comparison_collision':
            original['period']=original.pop('amount')
            args['metrics']='period,other';chart.update(x_col='_period',y_col='period')
            expected_fields=['period']
        if mode=='comparison_group':
            args['dimensions']='region';chart['color_col']='region'
            expected_fields=['amount','region'];expected_values=[[10,30],[20,40]]
        if mode=='comparison_ratio':
            args.update(metrics='ratio',metric_formulas={'ratio':{'operator':'ratio_of_sums','numerator':'amount','denominator':'base'}})
            chart['y_col']='ratio';expected_fields=['amount','base'];expected_values=[[.15,.35]]
        operations=('description','chart')
        row_scope={'period_a':args['period_a'],'period_b':args['period_b'],'filters':{'date_column':'when'}}
    else:
        method='curve_fitting';operations=('description','chart');row_scope=None
        chart.update(x_col='x',y_col='actual')
        expected_values=[[10,20,40,80,160]]
        if mode in {'curve_long','curve_fit'}:
            original=pd.DataFrame({'age':[1,2,3,4,5],'value':[10,20,40,80,160]})
            args={'name':'result_source','x_col':'age','y_col':'value','zero_values':'keep'}
            expected_fields=['age','value']
            if mode=='curve_fit':chart['y_col']='exponential_fit'
        else:
            original=pd.DataFrame({'s1':[8,12],'s2':[16,24],'s3':[32,48],'s4':[64,96],'s5':[128,192]})
            args={'name':'result_source','series_columns':','.join(original.columns),'zero_values':'keep'}
            expected_fields=sorted(original.columns)
            if mode=='curve_weighted':
                original['people']=[1,3];original['mature']=[5,5]
                args.update(weight_col='people',mature_through_col='mature')
                expected_fields=sorted(args['series_columns'].split(','));expected_values=[[11,22,44,88,176]]
    persist_original_data(loop,'result_source',original)
    native_operation_request(loop,'Compute the original method and display only the selected original result fields under this one permission.',
                             [method,'create_chart'])
    permission=scope(datasets=('result_source',),operations=operations)
    permitted_fields=expected_fields if allow_all else [field for field in expected_fields if field!=expected_fields[-1]]
    if len(expected_fields)==1 and not allow_all:permitted_fields=['other']
    permission['output_limits']=[{'source_ref':'result_source','fields':permitted_fields,
                                  'row_scope':row_scope,'granularities':['aggregate']}]
    author=authorize_existing_request(loop,permitted=(method,'create_chart'),business_scope=permission,
        proposed=[ToolCall('original_method',method,args)])
    producer_id,produced=native_tool_receipt(loop,'registry',method,args)
    assert producer_id
    producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==producer_id)
    if mode.startswith('curve'):assert [point['y'] for point in produced['points']]==expected_values[0]
    chart['result_ref']=producer['detail_ref']['path']
    if allow_all:
        from data_agent.agent.publication import runtime
        from data_agent.agent.publication.turns import RequestFrame
        runtime.publication_prompt(loop)
        frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        offered=model_product_slots(json.loads(frame.view_json))
        actual=json.loads(frame.products_json)['claim']
        proof=next(row['ref'] for row in offered.values() if row['kind']=='claim'
            and actual[row['ref']]['value'] is not None
            and all(part['receipt_id']==producer_id for part in actual[row['ref']]['basis_refs']))
        chart.update(purpose='evidence',evidence_ids=proof)
    rid,result=native_tool_receipt(loop,'registry','create_chart',chart,result_kind='tool')
    assert rid and not result.is_error and result.artifacts,result
    meta_path=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    raw=meta_path.read_bytes();metadata=json.loads(raw)
    assert metadata['plotted_source_fields']==expected_fields
    if mode=='curve_weighted':
        assert args['weight_col']=='people' and args['mature_through_col']=='mature'
        assert not {'people','mature'} & set(metadata['plotted_source_fields'])
        assert 'people' not in json.dumps(metadata['figure']) and 'mature' not in json.dumps(metadata['figure'])
    assert set(metadata['plotted_result_fields'])=={chart['x_col'],chart['y_col'],*([chart['color_col']] if chart.get('color_col') else [])}
    values=[_plot_array_values(trace['y']) for trace in metadata['figure']['data']]
    assert len(values)==len(expected_values)
    for actual,expected in zip(values,expected_values):assert actual==pytest.approx(expected)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,
        receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    output=artifact['target']['chart_binding']['output_scope']
    expected_scope={'granularity':'aggregate','fields':expected_fields,'row_scope':row_scope}
    if mode.startswith('comparison'):expected_scope['reference_date']='2026-09-10T00:00:00'
    assert output==expected_scope
    original_scope,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(original_scope,grants,authorization,rows,claims,artifacts,effects)
    assert (artifact['id'] not in excluded) is allow_all
    public=tool_display_projection(loop.context,receipt,result.to_web())
    assert result.data['artifact_path'] not in public['summary']
    loop._auto_save()
    assert not any(row.get('id')==artifact['id'] for row in public_artifacts(loop.session_id,context=loop.context))
    if allow_all:_publish_scoped_chart_fixture(loop,rid,'Original result values')
    for projected in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row.get('id')==artifact['id'] for row in projected) is allow_all
    assert meta_path.read_bytes()==raw and len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'result_source'),original)


@pytest.mark.parametrize('mode',['direct_default','direct_time','curve_result'])
@pytest.mark.parametrize('window',['union','excludes_last','unknown_date','unknown_column'])
def test_chart_date_disclosure_uses_the_explicit_column_and_complete_original_source_bound(engine,monkeypatch,mode,window):
    import json
    import pandas as pd
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.tools.chart_contract import _plot_array_values
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    dates=['2026-09-01','2026-09-10','2026-09-10']
    original=pd.DataFrame({'when':dates,'amount':[10,20,30]})
    if mode=='curve_result':
        original=pd.DataFrame({'when':dates+['2026-09-10','2026-09-10'],
                               'age':[1,2,3,4,5],'value':[10,20,40,80,160]})
    if window=='unknown_date':original.loc[1,'when']=None
    if mode=='direct_time':original['when']=pd.to_datetime(original['when'])
    persist_original_data(loop,'date_source',original)
    methods=(['top_n','create_chart'] if window=='union' else ['create_chart']) if mode!='curve_result' else ['curve_fitting','create_chart']
    native_operation_request(loop,'Compute the original chart; disclose values only within these exact two date windows, using when as the date column.',methods)
    permission=scope(datasets=('date_source',),operations=('description','chart'))
    rows={'period_a':'2026-09-01~2026-09-01',
          'period_b':'2026-09-02~2026-09-02' if window=='excludes_last' else '2026-09-10~2026-09-10',
          'filters':{'date_column':'absent' if window=='unknown_column' else 'when'}}
    fields=['age','value'] if mode=='curve_result' else ['amount','when'] if mode=='direct_time' else ['amount']
    permission['output_limits']=[{'source_ref':'date_source','fields':fields,'row_scope':rows,
        'granularities':['records'] if mode=='direct_default' else ['aggregate','records'] if mode=='direct_time' else ['aggregate']}]
    args={'chart_type':'line','data':'date_source','purpose':'evidence' if window=='union' else 'exploratory','title':'Original observations'}
    if mode=='direct_time':args.update(x_col='when',y_col='amount',aggregation='sum')
    first={'name':'date_source','x_col':'age','y_col':'value','zero_values':'keep'} if mode=='curve_result' else {'name':'date_source','sort_by':'amount','ascending':True,'n':3,'columns':'when,amount' if mode=='direct_time' else 'amount'}
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('actual_first',methods[0],first if methods[0]!='create_chart' else args)])
    if mode=='curve_result':
        rid,curve=native_tool_receipt(loop,'registry','curve_fitting',first)
        assert [point['y'] for point in curve['points']]==[10,20,40,80,160]
        producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        args.update(result_ref=producer['detail_ref']['path'],x_col='x',y_col='actual')
    elif window=='union':
        producer_id,ranking=native_tool_receipt(loop,'registry','top_n',first)
        assert producer_id and [row['amount'] for row in ranking['records']]==[10,20,30]
        producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==producer_id)
    if window=='union':
        from data_agent.agent.publication import runtime
        from data_agent.agent.publication.products import read_products
        proofs,_=read_products(loop.context.analysis_state,producer)
        proof,=[row for row in proofs if row['basis_refs'][0]['result_path']==(['points'] if mode=='curve_result' else ['records'])]
        runtime.publication_prompt(loop)
        assert any(row['ref']==proof['id'] for row in model_product_slots(loop._publication_request_view).values())
        args['evidence_ids']=proof['id']
    rid,result=native_tool_receipt(loop,'registry','create_chart',args,result_kind='tool')
    assert rid and not result.is_error and result.artifacts,result
    meta_path=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    raw=meta_path.read_bytes();metadata=json.loads(raw)
    plotted=[_plot_array_values(trace['y']) for trace in metadata['figure']['data']]
    if mode=='curve_result':assert plotted==[[10,20,40,80,160]]
    elif mode=='direct_default':assert plotted==[[10,20,30]]
    else:assert plotted==[[10,30] if window=='unknown_date' else [10,50]]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,catalogue,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    assert artifact['target']['chart_binding']['output_scope']['row_scope'] is None
    original_scope,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(original_scope,grants,authorization,catalogue,claims,artifacts,effects)
    visible=window=='union'
    assert (artifact['id'] not in excluded) is visible
    public=tool_display_projection(loop.context,receipt,result.to_web())
    assert result.data['artifact_path'] not in public['summary']
    loop._auto_save()
    assert not any(row.get('id')==artifact['id'] for row in public_artifacts(loop.session_id,context=loop.context))
    if visible:_publish_scoped_chart_fixture(loop,rid,'Original observations')
    for projected in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row.get('id')==artifact['id'] for row in projected) is visible
    assert meta_path.read_bytes()==raw and len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'date_source'),original)


@pytest.mark.parametrize('case,execute,visible',[
    ('source_clock_gap',False,False),('source_clock_points',True,True),
    ('source_calendar_day',True,True),('source_calendar_empty',True,True),
    ('source_bad_empty',False,False),('output_clock_gap',True,False),
    ('output_clock_points',True,True),('output_bad_empty',True,False),
    ('source_relative_month',True,True),('output_relative_month',True,True),
    ('source_relative_empty',False,False),('output_relative_empty',True,False)])
def test_source_and_disclosure_clock_unions_preserve_gaps_and_calendar_end_days(engine,case,execute,visible):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01T08:00:00','2026-09-01T12:00:00','2026-09-01T18:00:00']),
                           'amount':[10,20,20]})
    if case.endswith('_points'):original=original.iloc[[0,2]].copy()
    if case.endswith('_empty'):original=original.iloc[:0].copy()
    persist_original_data(loop,'clock_source',original)
    native_operation_request(loop,'Export only authorized source rows; keep exact source and output time constraints distinct.', ['export_data'])
    permission=scope(datasets=('clock_source',),operations=('data_export',))
    window={'period_a':'2026-09-01T08:00:00~2026-09-01T09:00:00',
            'period_b':'2026-09-01T17:00:00~2026-09-01T18:00:00','filters':{'date_column':'when'}}
    if case.startswith('source_calendar'):
        window={'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'when'}}
    if 'bad_empty' in case:window={'start_date':'NaT','end_date':'NaT','filters':{'date_column':'when'}}
    if 'relative_' in case:window={'period_a':'this_month','filters':{'date_column':'when'}}
    if case.startswith('source_'):permission['sources'][0]['row_scope']=window
    else:permission['output_limits']=[{'source_ref':'clock_source','fields':list(original.columns),
                                       'row_scope':window,'granularities':['records']}]
    args={'name':'clock_source','path':'output/clock.csv','fmt':'csv'}
    author=authorize_existing_request(loop,permitted=('export_data',),business_scope=permission,
        proposed=[ToolCall('clock_export','export_data',args)])
    entered=[]
    rid,result=native_tool_receipt(loop,'registry','export_data',args,before_execute=lambda:entered.append('export'))
    assert bool(rid) is execute and bool(entered) is execute
    if execute:
        path=cfg.sessions_resolved.parent/result['artifact_path']
        raw=path.read_bytes();exported=pd.read_csv(path)
        assert exported['amount'].tolist()==original['amount'].tolist()
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
        artifact,=artifacts
        granted,grants,authorization=receipt_output_scope(loop.context,receipt)
        excluded=disclosure_exclusions(granted,grants,authorization,rows,claims,artifacts,effects)
        assert (artifact['id'] not in excluded) is visible
        loop._auto_save()
        for view in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
            assert any(row.get('id')==artifact['id'] for row in view) is visible
        assert path.read_bytes()==raw
    else:
        assert result['error_type']=='execution_not_authorized'
        assert not (cfg.sessions_resolved/loop.session_id/'output'/'clock.csv').exists()
        assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='export_data']
    assert len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'clock_source'),original)


@pytest.mark.parametrize('source_clock_limit',[False,True])
@pytest.mark.parametrize('route',['registry','direct'])
def test_period_parameter_domain_matches_actual_whole_day_effect_without_relaxing_source_clock_acl(engine,source_clock_limit,route):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import verified_dispatch_original,read_original_frame
    loop,cfg=engine
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01T08:00:00','2026-09-01T12:00:00','2026-09-01T18:00:00','2026-09-02T12:00:00']),
                           'amount':[10,20,20,40]})
    persist_original_data(loop,'period_clock_source',original)
    native_operation_request(loop,'Use the authorized daily comparison method and preserve its actual full-day scope.', ['compare_periods'])
    permission=scope(datasets=('period_clock_source',),operations=('description',),limits=[
        {'tool':'compare_periods','parameter':'period_a','values':['2026-09-01~2026-09-01']},
        {'tool':'compare_periods','parameter':'period_b','values':['2026-09-02~2026-09-02']}])
    permission['sources'][0]['row_scope']=({'period_a':'2026-09-01T09:00:00~2026-09-01T17:00:00',
        'period_b':'2026-09-02T09:00:00~2026-09-02T17:00:00','filters':{'date_column':'when'}} if source_clock_limit else
        {'start_date':'2026-09-01','end_date':'2026-09-02','filters':{'date_column':'when'}})
    args={'name':'period_clock_source','date_col':'when','metrics':'amount',
          'period_a':'2026-09-01T09:00:00~2026-09-01T17:00:00','period_b':'2026-09-02T09:00:00~2026-09-02T17:00:00'}
    author=authorize_existing_request(loop,permitted=('compare_periods',),business_scope=permission,
        proposed=[ToolCall('daily_method','compare_periods',args)])
    entered=[]
    rid,result=native_tool_receipt(loop,route,'compare_periods',args,before_execute=lambda:entered.append('comparison'))
    assert bool(rid) is (not source_clock_limit) and bool(entered) is (not source_clock_limit)
    if rid:
        values=result['metrics']['amount']['exact_aggregates']
        assert tuple(values[key] for key in ('period_a','period_b','diff'))==(50,40,-10)
        assert result['period_a']['rows']==3 and result['period_b']['rows']==1
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        binding,_=verified_dispatch_original(loop,receipt)
        for key in ('period_a','period_b'):
            assert receipt['arguments'][key]==args[key]==receipt['method_parameters'][key]==binding['method_parameters'][key]
    else:
        assert result['error_type']=='execution_not_authorized'
        assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='compare_periods']
    assert len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'period_clock_source'),original)


@pytest.mark.parametrize('mode,expected',[
    ('clock_union',30),('calendar_day',50),('relative_month',50),
    ('clock_empty',0),('bad_empty',None),('relative_empty',None)])
def test_python_child_and_original_receipt_preserve_exact_clock_projection(engine,monkeypatch,mode,expected):
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.facts import load_execution_binding,load_receipt_result
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.tools import sandbox
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01T08:00:00','2026-09-01T12:00:00','2026-09-01T18:00:00']),
                           'amount':[10,20,20],'secret':[777,888,999]})
    if mode.endswith('_empty'):original=original.iloc[:0].copy()
    persist_original_data(loop,'python_clock_source',original)
    native_operation_request(loop,'Run the authorized Python sum only on amount within the exact original date/time union.', ['run_python'])
    permission=scope(datasets=('python_clock_source',),operations=('python',))
    window={'period_a':'2026-09-01T08:00:00~2026-09-01T09:00:00',
            'period_b':'2026-09-01T17:00:00~2026-09-01T18:00:00','filters':{'date_column':'when'}}
    expected_ranges=[['2026-09-01T08:00:00','2026-09-01T09:00:00'],
                     ['2026-09-01T17:00:00','2026-09-01T18:00:00']]
    if mode=='calendar_day':
        window={'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'when'}}
        expected_ranges=[['2026-09-01T00:00:00','2026-09-01T23:59:59.999999999']]
    if mode.startswith('relative_'):
        window={'period_a':'this_month','filters':{'date_column':'when'}}
        expected_ranges=[['2026-09-01T00:00:00','2026-09-01T23:59:59.999999999']]
    if mode=='bad_empty':window={'start_date':'NaT','end_date':'NaT','filters':{'date_column':'when'}}
    permission['sources'][0].update(fields=['amount'],row_scope=window)
    args={'code':"result={'sum':float(get_dataset('python_clock_source')['amount'].sum())}",
          'inputs':['python_clock_source'],'outputs':[{'key':'sum','kind':'measurement'}],
          'purpose':'original scoped amount sum'}
    author=authorize_existing_request(loop,permitted=('run_python',),business_scope=permission,
        proposed=[ToolCall('scoped_python','run_python',args)])
    execute=sandbox._execute_isolated;sent=[]
    def observe(code,timeout,datasets,stop_requested=None):
        supplied=datasets['python_clock_source']
        assert list(supplied.columns)==['amount'] and not supplied.attrs
        assert supplied.index.tolist()==list(range(len(supplied)))
        assert supplied['amount'].tolist()==([] if mode=='clock_empty' else [10,20] if mode=='clock_union' else [10,20,20])
        sent.append(supplied.copy())
        return execute(code,timeout,datasets,stop_requested)
    monkeypatch.setattr(sandbox,'_execute_isolated',observe)
    rid,result=native_tool_receipt(loop,'registry','run_python',args)
    assert bool(rid) is (expected is not None) and bool(sent) is (expected is not None)
    if rid:
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        assert result['result_data']=={'sum':expected}
        view=result['input_views']['python_clock_source']
        assert view=={'fields':['amount'],'row_scopes':[{'date_column':'when','ranges':expected_ranges}],
                      'rows':0 if mode=='clock_empty' else 2 if mode=='clock_union' else 3}
        frozen=load_execution_binding(loop.context,receipt)['operation_binding']['input_projections']['python_clock_source']
        assert frozen=={key:value for key,value in view.items() if key!='rows'}
        loop._auto_save()
        def cold_read():
            state=load_analysis_state(loop.session_id)
            cold=AgentContext(session_id=loop.session_id,project_name=state.project_name,analysis_state=state)
            assert cold.workspace._restore_persisted_snapshot('python_clock_source')
            with use_agent_context(cold):
                saved=load_receipt_result(session_id=loop.session_id,receipt_id=rid,operation=True)[2]
                effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
                return saved,effect
        saved,effect=Context().run(cold_read)
        assert saved['input_views']==result['input_views'] and saved['result_data']=={'sum':expected}
        assert effect['details']['input_views']==result['input_views']
        assert len(sent)==1  # Reading the original cannot re-execute the child.
    else:
        assert result['error_type']=='execution_not_authorized'
        assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='run_python']
    assert len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'python_clock_source'),original)


@pytest.mark.parametrize('method',['compare_periods','contribute_decomposition'])
@pytest.mark.parametrize('relative',['this_month','last_month'])
@pytest.mark.parametrize('route',['registry','direct'])
def test_relative_disclosure_uses_each_original_methods_actual_reference_after_exclusions(engine,monkeypatch,method,relative,route):
    import json
    import pandas as pd
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01','2026-09-01','2026-09-10','2026-09-10','2026-10-01']),
                           'region':['A','B','A','B',None],'amount':[10,20,30,40,None]})
    persist_original_data(loop,'relative_source',original)
    methods=[method]+(['create_chart'] if method=='compare_periods' else [])
    native_operation_request(loop,'Compute the two selected original windows; apply disclosure only within the original methods actual relative month.', methods)
    args={'name':'relative_source','date_col':'when','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-10~2026-09-10'}
    if method=='compare_periods':args['metrics']='amount'
    else:args.update(metric='amount',dimension='region',agg_func='sum')
    permission=scope(datasets=('relative_source',),operations=('description','chart'))
    permission['output_limits']=[{'source_ref':'relative_source','fields':['amount','region'],
        'row_scope':{'period_a':relative,'filters':{'date_column':'when'}},'granularities':['aggregate']}]
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('actual_relative_method',method,args)])
    rid,result=native_tool_receipt(loop,route,method,args)
    assert rid
    reference='2026-10-01T00:00:00' if method=='compare_periods' else '2026-09-10T00:00:00'
    assert result['reference_date']==reference
    if method=='compare_periods':
        values=result['metrics']['amount']['exact_aggregates']
        assert tuple(values[key] for key in ('period_a','period_b','diff'))==(30,70,40)
    else:
        assert result['period_a']['value']==30 and result['period_b']['value']==70 and result['total_change']==40
        assert result['observation']['excluded_rows']==1
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    assert claims
    assert all(claim['target']['output_scope']['reference_date']==reference for claim in claims)
    permitted,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(permitted,grants,authorization,rows,claims,artifacts,effects)
    visible=(relative=='last_month') if method=='compare_periods' else (relative=='this_month')
    for claim in claims:
        global_audit=method=='contribute_decomposition' and claim['basis_refs'][0]['result_path'] in (['observation'],['parameters'],['status'])
        assert (claim['id'] not in excluded) is (visible and not global_audit)
    public=tool_display_projection(loop.context,receipt,{'summary':json.dumps(result,ensure_ascii=False)})
    if not visible:assert public['summary']=='工具原件已保存；受限内容未公开。'
    chart_id=None
    if method=='compare_periods':
        from data_agent.agent.publication import runtime
        runtime.publication_prompt(loop)
        proof=next((claim for claim in claims if claim['id'] not in excluded and claim['value'] is not None),None)
        chart_id,chart=native_tool_receipt(loop,'registry','create_chart',{
            'chart_type':'line','result_ref':receipt['detail_ref']['path'],'x_col':'period','y_col':'amount',
            'purpose':'evidence' if visible else 'exploratory','evidence_ids':proof['id'] if visible else '', 'title':'Actual compared values'},result_kind='tool')
        assert chart_id and not chart.is_error
        graph_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==chart_id)
        _,graphs,_,_,_,_,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={chart_id},_with_rows=True)
        graph,=graphs
        assert graph['target']['chart_binding']['output_scope']['reference_date']==reference
    loop._auto_save()
    def cold_read():
        state=load_analysis_state(loop.session_id)
        cold=AgentContext(session_id=loop.session_id,project_name=state.project_name,analysis_state=state)
        assert cold.workspace._restore_persisted_snapshot('relative_source')
        with use_agent_context(cold):
            cc,aa,_,_,ee,rr,_=collect_products(state,loop.session_id,receipt_ids={rid},_with_rows=True)
            scope_original,gg,authorization=receipt_output_scope(cold,next(row for row in state.tool_receipts if row['id']==rid))
            return cc,disclosure_exclusions(scope_original,gg,authorization,rr,cc,aa,ee)
    cold_claims,cold_excluded=Context().run(cold_read)
    assert cold_claims==claims and cold_excluded==excluded
    if chart_id:
        assert not any(row.get('id')==graph['id'] for row in public_artifacts(loop.session_id,context=loop.context))
        if visible:_publish_scoped_chart_fixture(loop,chart_id,'Actual compared values')
        for view in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
            assert any(row.get('id')==graph['id'] for row in view) is visible
    assert len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'relative_source'),original)


@pytest.mark.parametrize('method',['read_file','load_data','reload_data'])
@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('alias',['session','relative','absolute'])
def test_private_aa_original_does_not_become_generic_file_or_input_authority_with_full_file_source_grants(engine,tmp_path,method,route,alias):
    import hashlib
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.history import load_session
    from tests.test_completed_business_continuation import completed_original
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    _,_,reference,answer,raw=completed_original(loop,cfg)
    original=cfg.sessions_resolved/loop.session_id/reference['path']
    assert original.read_bytes()==raw
    persist_original_data(loop,'reload_target',pd.DataFrame({'amount':[7,13]}))
    independent=cfg.project_resolved/'independent_allowed.csv'
    independent.parent.mkdir(parents=True,exist_ok=True);independent.write_bytes(b'amount\n10\n20\n')
    private='sessions/'+loop.session_id+'/'+reference['path']
    target=private if alias=='session' else reference['path'] if alias=='relative' else str(original)
    methods=list(dict.fromkeys(['read_file','list_files',method]))
    native_operation_request(loop,'Read the independent allowed CSV first; preserve the exact accepted reply through its controlled source, without treating its private host snapshot as a generic file or dataset.',methods)
    permission=scope(datasets=(),operations=('file_read','reference','data_input'))
    permission['files']=[{'path':str(independent),'sha256':'sha256:'+hashlib.sha256(independent.read_bytes()).hexdigest()},
                         {'path':private,'sha256':reference['sha256']}]
    permission['sources']=[{'source_ref':row['path'],'operations':['file_read','data_input'],
        'fields':None,'row_scope':None,'allow_derived':False} for row in permission['files']]
    # Preserve the existing reload target/source intersection, so the negative
    # cannot pass only because its current target was omitted from C14.
    permission['sources'].append({'source_ref':'reload_target','operations':['data_input'],
        'fields':None,'row_scope':None,'allow_derived':False})
    first={'path':str(independent),'max_chars':2000}
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('independent_file','read_file',first)])
    good,page=native_tool_receipt(loop,'registry','read_file',first)
    assert good and page['content']=='amount\n10\n20\n'
    listed,catalog=native_tool_receipt(loop,'registry','list_files',{'pattern':'**/*'})
    assert listed and any(row['canonical_path']==str(independent.resolve()) for row in catalog['entries'])
    assert not any(row['canonical_path']==str(original.resolve()) for row in catalog['entries'])
    before=loop.context.workspace._publication_source_identities();entered=[]
    args={'path':target,'max_chars':2000} if method=='read_file' else {
        'source':target,'name':'reload_target' if method=='reload_data' else 'private_host_copy','fmt':'json'}
    rid,result=native_tool_receipt(loop,route,method,args,before_execute=lambda:entered.append('native body'))
    assert not rid and not entered and result['error_type']=='execution_not_authorized'
    assert loop.context.workspace._publication_source_identities()==before
    assert not loop.context.workspace._publication_data_identity('private_host_copy')
    assert read_original_frame(loop,'reload_target')['amount'].tolist()==[7,13]
    assert original.read_bytes()==raw and read_answer(loop.session_id,reference)==answer
    saved=load_session(loop.session_id)
    reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format='markdown')
    assert exported['status']=='exported'
    assert answer['body'] in (cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
    assert len(author.requests)==1


@pytest.mark.parametrize('method',['record_data_requirement','record_analysis_spec','record_evidence_record'])
@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('restriction',['none','aggregate_only','field_subset'])
def test_research_originals_keep_saved_effects_without_disclosing_unproved_notes(engine,method,route,restriction):
    import hashlib
    import json
    from urllib.parse import urlencode
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.products import tool_display_projection
    from data_agent.session.history import list_artifacts
    from data_agent.session.public_messages import public_artifacts
    from data_agent.web.app import create_app
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_records import _planning_payload,_planning_args,_evidence_record_payload
    loop,cfg=engine
    marker='PRIVATE_RESEARCH_Alice_Bob_Carol'
    independent=cfg.project_resolved/'allowed_work_copy.csv'
    independent.parent.mkdir(parents=True,exist_ok=True);independent.write_bytes(b'amount\n10\n20\n')
    methods=['describe_dataset',method,'read_file','list_files']
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10,20],'person':['Alice','Bob']}))
    native_operation_request(loop,'Compute the exact amount total and retain research as an annotation; formal disclosure follows the original output scope.',
        methods)
    permission=scope(operations=('inspection','research','reference','file_read'))
    permission['files']=[{'path':str(independent),'sha256':'sha256:'+hashlib.sha256(independent.read_bytes()).hexdigest()}]
    permission['sources'].append({'source_ref':str(independent),'operations':['file_read'],'fields':None,'row_scope':None,'allow_derived':False})
    if restriction!='none':permission['output_limits']=[{'source_ref':'orders',
        'fields':['amount'] if restriction=='field_subset' else None,'row_scope':None,'granularities':['aggregate']}]
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('real_total','describe_dataset',{'name':'orders'})])
    calculated,actual=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders'})
    assert calculated and next(field['stats']['sum'] for field in actual['field_statistics'] if field['name']=='amount')==30
    if method=='record_evidence_record':
        payload=_evidence_record_payload('upsert');payload.update(claim=marker,result_summary=marker)
        arguments={'record_json':payload}
    else:
        payload=_planning_payload(method,'original_note');payload['goal']=marker
        arguments=_planning_args(method,payload)
    rid,result=native_tool_receipt(loop,route,method,arguments)
    assert rid and result.get('saved') and 'error' not in result,result
    own=cfg.sessions_resolved/loop.session_id
    path=cfg.sessions_resolved.parent/result['saved'];raw=path.read_bytes()
    assert marker in raw.decode('utf-8')
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    assert effect['action']==method and effect['object']['identity']['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    projected=tool_display_projection(loop.context,receipt,result)
    assert marker not in json.dumps(projected,ensure_ascii=False)
    manifest=list_artifacts(loop.session_id);record=next(row for row in manifest if row['path']==result['saved'])
    assert marker in record['description']
    for records in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row['path']==result['saved'] for row in records)==(restriction=='none')
        assert (marker in json.dumps(records,ensure_ascii=False))==(restriction=='none')
    listed,catalog=native_tool_receipt(loop,route,'list_files',{'pattern':'**/*'})
    assert listed and any(row['canonical_path']==str(independent.resolve()) for row in catalog['entries'])
    full,whole=native_tool_receipt(loop,route,'read_file',{'path':str(independent),'max_chars':2000})
    partial,part=native_tool_receipt(loop,route,'read_file',{'path':str(independent),'max_chars':5})
    assert full and whole['content']=='amount\n10\n20\n' and partial and part['next_offset'] is not None
    loop._auto_save()
    query=urlencode({'session_id':loop.session_id,'receipt_id':listed})
    with create_app().test_client() as http:
        for endpoint in ('/api/artifacts/'+loop.session_id,'/api/sessions/'+loop.session_id+'/artifacts-list'):
            response=http.get(endpoint)
            assert response.status_code==200
            assert (marker in response.get_data(as_text=True))==(restriction=='none')
        for reference in (result['saved'],'sessions/'+loop.session_id+'/analysis_flow/../'+result['saved'].split('sessions/'+loop.session_id+'/',1)[1]):
            response=http.get('/api/files/'+reference)
            assert response.status_code==(200 if restriction=='none' else 403)
            if restriction=='none':assert response.data==raw
            else:assert marker not in response.get_data(as_text=True)
        public_state=http.get('/api/sessions/'+loop.session_id+'/analysis')
        assert public_state.status_code==200 and 'state' not in public_state.get_json()
        assert marker not in public_state.get_data(as_text=True)
        assert public_state.get_json()['summary']['evidence_records']==(1 if method=='record_evidence_record' else 0)
        assert http.get('/api/files/sessions/'+loop.session_id+'/analysis_state.json').status_code==403
        assert http.get('/api/files/allowed_work_copy.csv').status_code==403
        source=http.get('/api/files/allowed_work_copy.csv?'+query)
        assert source.status_code==200 and source.data==b'amount\n10\n20\n'
        read_query=urlencode({'session_id':loop.session_id,'receipt_id':full})
        read_source=http.get('/api/files/allowed_work_copy.csv?'+read_query)
        assert read_source.status_code==200 and read_source.data==source.data
        assert http.get('/api/files/allowed_work_copy.csv?'+urlencode({'session_id':loop.session_id,'receipt_id':partial})).status_code==403
        # Losing or relabelling a registry entry cannot supply a missing original
        # research disclosure proof. All exact originals and old indices survive.
        index=own/'artifacts.json';index_raw=index.read_bytes()
        try:
            for role in ('legacy_analysis_detail','conversation_md'):
                relabelled=[dict(row,type=role) if row['path']==record['path'] else row for row in manifest]
                index.write_text(json.dumps(relabelled),encoding='utf-8')
                assert http.get('/api/files/'+record['path']).status_code==403
                for records in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
                    assert not any(row['path']==record['path'] for row in records)
                    assert marker not in json.dumps(records,ensure_ascii=False)
            index.write_text(json.dumps([row for row in manifest if row['path']!=record['path']]),encoding='utf-8')
            assert http.get('/api/files/'+record['path']).status_code==403
        finally:index.write_bytes(index_raw)
    assert path.read_bytes()==raw and list_artifacts(loop.session_id)==manifest and len(author.requests)==1


@pytest.mark.parametrize('accept',[True,False])
@pytest.mark.parametrize('text_location',['title','annotation_only'])
def test_restricted_chart_open_text_is_private_until_the_original_once_review_and_saved_aa(engine,monkeypatch,accept,text_location):
    import json
    import hashlib
    import pandas as pd
    from pathlib import Path
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.session.public_messages import public_artifacts,public_messages
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.web.app import create_app
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.test_publication_runtime_chart_artifact_writes import _S3_WRITE_PNG
    loop,cfg=engine
    monkeypatch.setattr(Figure,'to_image',lambda *args,**kwargs:_S3_WRITE_PNG)
    marker='PRIVATE_OPEN_TEXT_Alice'
    title=('Amount observations' if accept else marker) if text_location=='title' else ''
    annotation=('Exploratory amount observations' if accept else marker) if text_location=='annotation_only' else None
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10,20,30]}))
    native_operation_request(loop,'Draw the exact amount observations; disclose the allowed values and preserve the original evidence boundary.',['describe_dataset','create_chart'])
    permission=scope(operations=('inspection','chart'))
    permission['output_limits']=[{'source_ref':'orders','fields':['amount'],'row_scope':None,
        'granularities':['records','aggregate','metadata']}]
    arguments={'chart_type':'line','data':'orders','title':title,'purpose':'evidence'}
    if annotation is not None:arguments['chart_text']={'result_bound_note':annotation}
    author=authorize_existing_request(loop,permitted=['describe_dataset','create_chart'],business_scope=permission,
        proposed=[ToolCall('original_graph_source','describe_dataset',{'name':'orders'})])
    producer_id,_=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders'})
    producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==producer_id)
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication import runtime
    proof=read_products(loop.context.analysis_state,producer)[0][0]
    runtime.publication_prompt(loop)
    arguments['evidence_ids']=proof['id']
    rid,result=native_tool_receipt(loop,'registry','create_chart',arguments,result_kind='tool')
    assert rid and not result.is_error
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    own=cfg.sessions_resolved/loop.session_id
    metadata=json.loads((own/result.data['chart_metadata_ref']).read_bytes())
    assert metadata['figure']['layout'].get('title',{}).get('text','')==title
    from data_agent.tools.chart_contract import _plot_array_values
    assert _plot_array_values(metadata['figure']['data'][0]['y'])==[10,20,30]
    _,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    original_scope,grants,authorization=receipt_output_scope(loop.context,receipt)
    assert artifact['id'] not in disclosure_exclusions(original_scope,grants,authorization,rows,[],artifacts,effects)
    projected=tool_display_projection(loop.context,receipt,result.to_web())
    assert result.data['artifact_path'] not in projected['summary'] and marker not in json.dumps(projected)
    loop._auto_save()
    files={suffix:(own/'charts'/Path(result.data['artifact_path']).with_suffix(suffix).name).read_bytes()
        for suffix in ('.html','.json','.png')}
    for view in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert not any(row.get('id')==artifact['id'] for row in view) and marker not in json.dumps(view)
    current=build_workbench_view(loop.context.analysis_state,current_request=next(row for row in loop.context.analysis_state.answer_requirements if row.get('request_root')))
    assert marker not in json.dumps(current) and not any(row.get('reply_artifacts') for row in current['current_results'])
    with create_app().test_client() as http:
        for suffix in files:assert http.get('/api/files/'+Path(result.data['artifact_path']).with_suffix(suffix).as_posix()).status_code==403
    answer=_publish_scoped_chart_fixture(loop,rid,title,accept=accept,expected_annotation=annotation)
    assert any(row.get('ref')==artifact['id'] and row.get('disposition')=='accepted' for row in answer['render_trace']) is accept
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw_answer=(own/reference['path']).read_bytes()
    assert ('sha256:'+hashlib.sha256(raw_answer).hexdigest())==reference['sha256']
    if not accept:assert marker in raw_answer.decode('utf-8') and marker not in answer['body']
    for view in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row.get('id')==artifact['id'] for row in view) is accept
        assert marker not in json.dumps(view)
    saved=load_session(loop.session_id)
    assert marker not in json.dumps(public_messages(saved['messages'],loop.session_id))
    reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format='markdown')
    assert exported['status']=='exported'
    assert marker not in (cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
    with create_app().test_client() as http:
        for suffix,raw in files.items():
            response=http.get('/api/files/'+Path(result.data['artifact_path']).with_suffix(suffix).as_posix())
            assert response.status_code==(200 if accept else 403)
            if accept:assert response.data==raw
    assert all((own/'charts'/Path(result.data['artifact_path']).with_suffix(suffix).name).read_bytes()==raw for suffix,raw in files.items())
    assert (own/reference['path']).read_bytes()==raw_answer and len(author.requests)==1


@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('target',['proof','transcript','answer','registered_copy','download','lost_download'])
def test_export_working_destination_cannot_replace_originals_and_later_legal_export_keeps_same_c14(engine,route,target):
    import hashlib
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.compact import write_transcript
    from data_agent.session.history import list_artifacts,register_artifact
    from data_agent.web.app import create_app
    from tests.test_completed_business_continuation import completed_original
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    original_answer=None
    if target=='answer':
        _,_,reference,accepted,raw=completed_original(loop,cfg)
        original_answer=(reference,accepted,raw)
    persist_original_data(loop,'export_source',pd.DataFrame({'amount':[10,20]}))
    native_operation_request(loop,'Export the exact two original amount rows to a legal working file, preserving all published downloads and private proof originals.', ['export_data'])
    permission=scope(datasets=('export_source',),operations=('data_export',))
    arguments={'name':'export_source','path':'output/working.csv','fmt':'csv'}
    author=authorize_existing_request(loop,permitted=['export_data'],business_scope=permission,
        proposed=[ToolCall('first_working_copy','export_data',arguments)])
    rid,result=native_tool_receipt(loop,'registry','export_data',arguments)
    assert rid and result['output_scope']=={'granularity':'records','fields':['amount'],'row_scope':None}
    own=cfg.sessions_resolved/loop.session_id
    published=cfg.sessions_resolved.parent/result['artifact_path'];published_raw=published.read_bytes()
    assert pd.read_csv(published)['amount'].tolist()==[10,20]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    if target=='proof':path=own/receipt['detail_ref']['path']
    elif target=='transcript':path=write_transcript(loop.session_id,loop.messages)
    elif target=='answer':path=own/original_answer[0]['path']
    elif target=='registered_copy':
        path=own/'output'/'working.csv'
        register_artifact(loop.session_id,'sessions/'+loop.session_id+'/output/working.csv','file','Registered original')
    else:path=published
    before=path.read_bytes();manifest=own/'artifacts.json';manifest_raw=manifest.read_bytes()
    identity=loop.context.workspace._publication_data_identity('export_source')
    try:
        if target=='lost_download':
            manifest.write_text(json.dumps([row for row in list_artifacts(loop.session_id) if row['path']!=result['artifact_path']]),encoding='utf-8')
            with create_app().test_client() as http:
                assert http.get('/api/files/'+result['artifact_path']).status_code==403
        entered=[]
        refused,failed=native_tool_receipt(loop,route,'export_data',{
            'name':'export_source','path':'sessions/'+loop.session_id+'/'+path.relative_to(own).as_posix(),'fmt':'csv'},
            before_execute=lambda:entered.append('export producer'))
        assert not refused and not entered and failed['error_type']=='execution_not_authorized'
        assert path.read_bytes()==before and published.read_bytes()==published_raw
        assert loop.context.workspace._publication_data_identity('export_source')==identity
    finally:manifest.write_bytes(manifest_raw)
    working=cfg.project_resolved/'independent_working.csv'
    working.parent.mkdir(parents=True,exist_ok=True);working.write_bytes(b'amount\n999\n')
    later,exported=native_tool_receipt(loop,route,'export_data',{'name':'export_source','path':str(working),'fmt':'csv'})
    assert later and pd.read_csv(working)['amount'].tolist()==[10,20]
    assert exported['artifact_path']!=result['artifact_path']
    assert published.read_bytes()==published_raw and 'sha256:'+hashlib.sha256(published_raw).hexdigest()==result['sha256']
    assert path.read_bytes()==before
    assert read_original_frame(loop,'export_source')['amount'].tolist()==[10,20]
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='export_data'])==2
    assert len(author.requests)==1
    if original_answer:
        from data_agent.agent.publication.accepted_answers import read_answer
        reference,accepted,raw=original_answer
        assert (own/reference['path']).read_bytes()==raw and read_answer(loop.session_id,reference)==accepted


@pytest.mark.parametrize('method',['read_file','list_files'])
@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('restricted',[True,False])
def test_private_compound_file_products_keep_internal_reads_without_publishing_unknown_scope(engine,method,route,restricted):
    import hashlib
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import collect_products,tool_display_projection,public_product_view
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[40,50,60],'person':['Alice','Bob','Carol']}))
    independent=cfg.project_resolved/'independent.csv'
    independent.parent.mkdir(parents=True,exist_ok=True);independent.write_bytes(b'amount\n10\n20\n')
    methods=['preview_data','describe_dataset','read_file','list_files']
    native_operation_request(loop,'Compute the total and read the precise original result internally; publish only the permitted product scope, preserving the independent CSV.',methods)
    permission=scope(operations=('inspection','description','file_read','reference'))
    permission['files']=[{'path':str(independent),'sha256':'sha256:'+hashlib.sha256(independent.read_bytes()).hexdigest()}]
    permission['sources'].append({'source_ref':str(independent),'operations':['file_read'],'fields':None,'row_scope':None,'allow_derived':False})
    if restricted:permission['output_limits']=[{'source_ref':'orders','fields':['amount'],'row_scope':None,'granularities':['aggregate']}]
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('original_preview','preview_data',{'name':'orders','n':3})])
    first,preview=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':3})
    assert first and [row['amount'] for row in preview['data']]==[40,50,60]
    computed,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders'})
    assert computed and next(field['stats']['sum'] for field in result['field_statistics'] if field['name']=='amount')==150
    producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==first)
    private_path=cfg.sessions_resolved/loop.session_id/producer['detail_ref']['path'];raw=private_path.read_bytes()
    assert all(marker in raw.decode('utf-8') for marker in ('Alice','Bob','Carol'))
    arguments={'path':'sessions/'+loop.session_id+'/'+producer['detail_ref']['path'],'max_chars':2000} if method=='read_file' else {'pattern':'**/*'}
    rid,page=native_tool_receipt(loop,route,method,arguments)
    assert rid  # The original C14/source/result-handle guard still permits this internal read.
    if method=='read_file':assert 'Alice' in page['content']
    else:assert any(row['canonical_path']==str(private_path.resolve()) for row in page['entries'])
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    assert claims
    original_scope,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(original_scope,grants,authorization,rows,claims,artifacts,effects)
    assert all((claim['id'] in excluded)==restricted for claim in claims)
    assert public_product_view(loop.context,receipt,claims,[])[0]==[]
    public=tool_display_projection(loop.context,receipt,page)
    if restricted:
        assert public['summary']=='工具原件已保存；受限内容未公开。'
        assert all(marker not in json.dumps(public) for marker in ('Alice','Bob','Carol'))
    else:
        assert all(marker not in json.dumps(public) for marker in ('Alice','Bob','Carol'))
        assert '公开内容以本轮正式答复为准' in public['summary']
    # An independent, exactly selected file is not a private compound product.
    legal,source=native_tool_receipt(loop,route,'read_file',{'path':str(independent),'max_chars':2000})
    assert legal and source['content']=='amount\n10\n20\n'
    source_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==legal)
    projected=tool_display_projection(loop.context,source_receipt,source)
    assert ('10' in json.dumps(projected) and '20' in json.dumps(projected))
    assert private_path.read_bytes()==raw and len(author.requests)==1


def test_old_catalogue_original_keeps_bytes_but_cannot_requalify_a_private_aa_entry(engine,monkeypatch):
    from data_agent.tools import file_ops
    from data_agent.agent.publication.products import read_products
    from tests.test_completed_business_continuation import completed_original
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    loop,cfg=engine
    _,_,reference,answer,raw=completed_original(loop,cfg)
    original=cfg.sessions_resolved/loop.session_id/reference['path']
    native_operation_request(loop,'List currently readable source metadata without turning private AA originals into generic file authority.',['list_files'])
    from data_agent.llm.client import ToolCall
    author=authorize_existing_request(loop,permitted=['list_files'],business_scope=scope(datasets=(),operations=('reference',)),
        proposed=[ToolCall('original_catalogue','list_files',{'pattern':'**/*'})])
    # Controlled historical producer: capture and execute the exact old
    # catalogue rule before its immutable result is sealed. Never edit an
    # archived receipt or waive its hash to make the current refusal reachable.
    with monkeypatch.context() as old:
        old.setattr(file_ops,'_catalog_entry',file_ops._file_entry)
        rid,catalog=native_tool_receipt(loop,'registry','list_files',{'pattern':'**/*'})
        assert rid and any(row['canonical_path']==str(original.resolve()) for row in catalog['entries'])
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        assert read_products(loop.context.analysis_state,receipt)[0]
    detail=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];old_bytes=detail.read_bytes()
    with pytest.raises(ValueError,match='current readable role'):
        read_products(loop.context.analysis_state,receipt)
    current,now=native_tool_receipt(loop,'registry','list_files',{'pattern':'**/*'})
    assert current and not any(row['canonical_path']==str(original.resolve()) for row in now['entries'])
    assert detail.read_bytes()==old_bytes and original.read_bytes()==raw and len(author.requests)==1


@pytest.mark.parametrize('route',['registry','direct'])
def test_shared_project_working_copies_require_their_exact_receipt_and_original_scope(detached_engine,route):
    import hashlib
    import json
    import pandas as pd
    from contextvars import Context
    from types import SimpleNamespace
    from urllib.parse import urlencode
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import ToolCall
    from data_agent.session.workspace import Workspace
    from data_agent.session.history import list_artifacts
    from data_agent.web.app import create_app
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    first,cfg=detached_engine
    destination=cfg.project_resolved/'shared_export.csv'
    destination.parent.mkdir(parents=True,exist_ok=True)
    other=AgentLoop(client=object(),session_id='independent_export_session')
    other.context.workspace=Workspace()
    outputs=[];authors=[]
    for loop,restricted in ((first,True),(other,False)):
        with use_agent_context(loop.context):
            persist_original_data(loop,'export_source',pd.DataFrame({'amount':[10,20]}))
            args={'name':'export_source','path':str(destination),'fmt':'csv'}
            native_operation_request(loop,'Export this selected original table; preserve its independent disclosure scope.', ['export_data'])
            permission=scope(datasets=('export_source',),operations=('data_export',))
            if restricted:permission['output_limits']=[{'source_ref':'export_source','fields':None,'row_scope':None,'granularities':['aggregate']}]
            author=authorize_existing_request(loop,permitted=['export_data'],business_scope=permission,
                proposed=[ToolCall('shared_working_copy','export_data',args)])
            rid,result=native_tool_receipt(loop,route,'export_data',args)
            assert rid and result['shape']=={'rows':2,'columns':1}
            assert pd.read_csv(destination)['amount'].tolist()==[10,20]
            loop._auto_save();outputs.append((loop,rid,result));authors.append(author)
    raw=destination.read_bytes();assert outputs[0][2]['sha256']==outputs[1][2]['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    unrelated=cfg.project_resolved/'same_bytes_other_source.csv';unrelated.write_bytes(raw)
    original_manifest=list_artifacts(other.session_id)
    def check(warm):
        app=create_app()
        if warm:app.config['agent_manager']=SimpleNamespace(get=lambda sid:next((loop for loop in (first,other) if loop.session_id==sid),None))
        with app.test_client() as http:
            for loop,rid,result in outputs:
                query=urlencode({'session_id':loop.session_id,'receipt_id':rid})
                for name in ('shared_export.csv','./shared_export.csv','folder/../shared_export.csv'):
                    bare='/api/files/'+name
                    assert http.get(bare).status_code==403
                    response=http.get(bare+'?'+query)
                    assert response.status_code==(403 if loop is first else 200)
                    if loop is other:assert response.data==raw
                assert http.get('/api/files/same_bytes_other_source.csv?'+query).status_code==403
                other_rid=outputs[1 if loop is first else 0][1]
                assert http.get('/api/files/shared_export.csv?'+urlencode({'session_id':loop.session_id,'receipt_id':other_rid})).status_code==403
                formal=http.get('/api/files/'+result['artifact_path'])
                assert formal.status_code==(403 if loop is first else 200)
                if loop is other:assert formal.data==raw
            destination.write_bytes(b'amount\n999\n')
            try:
                second_query=urlencode({'session_id':other.session_id,'receipt_id':outputs[1][1]})
                assert http.get('/api/files/shared_export.csv?'+second_query).status_code==403
                formal=http.get('/api/files/'+outputs[1][2]['artifact_path'])
                assert formal.status_code==200 and formal.data==raw
            finally:destination.write_bytes(raw)
    check(True);Context().run(lambda:check(False))
    # Losing the exact formal registration never falls back to the mutable copy.
    index=cfg.sessions_resolved/other.session_id/'artifacts.json';index_raw=index.read_bytes()
    try:
        index.write_text('[]',encoding='utf-8')
        with create_app().test_client() as http:
            query=urlencode({'session_id':other.session_id,'receipt_id':outputs[1][1]})
            assert http.get('/api/files/shared_export.csv?'+query).status_code==403
            assert http.get('/api/files/'+outputs[1][2]['artifact_path']).status_code==403
    finally:index.write_bytes(index_raw)
    assert list_artifacts(other.session_id)==original_manifest and destination.read_bytes()==raw and unrelated.read_bytes()==raw
    assert all(len(author.requests)==1 for author in authors)
    assert all(len(loop.context.analysis_state.tool_receipts)==1 for loop in (first,other))


@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('restricted',[True,False])
def test_candidate_registration_and_rejected_words_do_not_bypass_once_review_disclosure(engine,route,restricted):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall,Response
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.products import tool_display_projection
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
    loop,cfg=engine
    marker='PRIVATE_CANDIDATE_Alice_Bob_Carol'
    safe='A change in the measurement process could explain the observed amount.'
    candidates=[{'statement':marker,'claim_type':'causal','target_metrics':['amount']},
        {'statement':safe,'claim_type':'descriptive','target_metrics':['amount']}]
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10,20,30],'person':['Alice','Bob','Carol']}))
    original=('Consider both competing explanations and report the exact amount total; retain the original evidence and do not disclose individual identities.' if restricted else
        'Consider both competing explanations and report the exact amount total; retain complete unreviewed candidate originals as pending data.')
    methods=['propose_hypotheses','describe_dataset']
    root=native_operation_request(loop,original,methods)
    declarations=[{'kind':'hypothesis','scope':{'datasets':['orders'],'metrics':['amount']}},
        {'kind':'measurement','scope':{'datasets':['orders'],'quantity':'sum','metrics':['amount']}}]
    declare_goal_deliveries(loop,[(root['id'],row['kind'],row['scope']) for row in declarations])
    permission=scope(operations=('hypotheses','inspection'))
    if restricted:permission['output_limits']=[{'source_ref':'orders','fields':['amount'],'row_scope':None,'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('register_original_candidates','propose_hypotheses',{'data':'orders','candidates':candidates})])
    rid,result=native_tool_receipt(loop,route,'propose_hypotheses',{'data':'orders','candidates':candidates})
    assert rid and [row['claim'] for row in result['hypothesis_set']['hypotheses']]==[marker,safe]
    calculated,total=native_tool_receipt(loop,route,'describe_dataset',{'name':'orders'})
    assert calculated and next(field['stats']['sum'] for field in total['field_statistics'] if field['name']=='amount')==60
    reference=loop.context.analysis_state.hypothesis_sets[-1]
    from pathlib import Path
    original_path=Path(reference['artifact_path']);original_raw=original_path.read_bytes()
    assert marker in original_raw.decode('utf-8')
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    display=tool_display_projection(loop.context,receipt,{'summary':json.dumps(result),'data':result})
    assert (marker in json.dumps(display))== (not restricted)
    loop._auto_save()
    def current_views():
        return build_workbench_view(loop.context.analysis_state),Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))
    for view in current_views():
        assert (marker in json.dumps(view))==(not restricted)
        assert view['pending_findings']
    with create_app().test_client() as http:
        response=http.get('/api/sessions/'+loop.session_id+'/trust')
        assert response.status_code==200 and (marker in response.get_data(as_text=True))==(not restricted)
    class Review(_NativeProductModel):
        def review_live(self,view):
            response=super().review_live(view);document=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='hypothesis' and part['text']==marker:
                    document['decisions'][slot].update(disposition='gap',relation='unresolved',reason='This candidate wording is not permitted for public delivery.')
                if part['kind']=='request' and part.get('purpose')!='business_obligation':
                    document['decisions'][slot].update(disposition='gap',reason='One requested explanation remains unavailable; retain the independent total and permitted alternative.')
            return Response(text=json.dumps(document,ensure_ascii=False))
    reviewer=Review('',None,None,None,[],review_original=original,review_proposals=declarations)
    reviewer.review_hypotheses={marker,safe}
    loop.auxiliary_llm_client=reviewer
    snapshot=component_snapshot(loop)
    assert {part['text'] for part in snapshot.as_dict()['hypotheses']}=={marker,safe}
    body,error=component_candidate(loop,snapshot=snapshot,sections=[])
    assert error is None and marker not in body and safe in body and '60' in body
    assert persist_component_answer(loop,{'role':'assistant'},body) is None
    answer_ref=loop.context.analysis_state.accepted_answers[-1];answer=read_answer(loop.session_id,answer_ref)
    assert any(part['text']==marker for part in answer['source_snapshot']['hypotheses'])
    for view in current_views():
        assert safe in json.dumps(view)
        if restricted:assert marker not in json.dumps(view)
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==answer_ref)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        raw=(cfg.sessions_resolved.parent/exported['artifact_path']).read_bytes()
        assert exported['status']=='exported' and marker.encode() not in raw and safe.encode() in raw
        with create_app().test_client() as http:
            response=http.get('/api/files/'+exported['artifact_path'])
            assert response.status_code==200 and response.data==raw
    assert original_path.read_bytes()==original_raw and len(author.requests)==1 and len(reviewer.audit_requests)==1


def test_selected_filter_effect_does_not_publish_private_predicate_arguments(engine):
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,native_terminal_draft,_NativeProductModel
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    loop,cfg=engine
    marker='PRIVATE_FILTER_Alice'
    persist_original_data(loop,'orders',pd.DataFrame({'person':[marker,'Bob','Carol'],'amount':[10,20,30]}))
    original='Create the filtered working table using the supplied predicate. Keep person values and predicate literals private; report the saved object identity.'
    args={'name':'orders','operation':'filter','condition':'person != "'+marker+'"','save_as':'filtered_orders'}
    root=native_operation_request(loop,original,['transform_data'])
    declaration=_operation_spec('transform_data',args,['orders'])
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('transformation',))
    permission['output_limits']=[{'source_ref':'orders','fields':['amount'],'row_scope':None,'granularities':['metadata']}]
    author=authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('actual_filter','transform_data',args)])
    rid,result=native_tool_receipt(loop,'registry','transform_data',args)
    actual=read_original_frame(loop,'filtered_orders')
    assert actual['amount'].tolist()==[20,30] and actual['person'].tolist()==['Bob','Carol']
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    assert marker in encode(effect['arguments']) and effect['arguments']['operation']=='filter'
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    loop.auxiliary_llm_client=reviewer
    body,error=runtime.publish(loop,native_terminal_draft(loop,product_refs=[('effect',effect['id'])]))
    assert error is None and '操作完成' in body and 'filter' in body and 'filtered_orders' in visible_text(body) and marker not in body
    assert len(author.requests)==1 and len(reviewer.audit_requests)<=1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    original_answer=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    assert marker in original_answer.decode('utf-8')
    answer=read_answer(loop.session_id,reference);view,_=build_view(answer,'turn')
    assert marker not in encode(view) and view['body']==body
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    assert marker not in encode(public_messages(saved['messages'],loop.session_id))
    warm=build_workbench_view(loop.context.analysis_state,current_request=root)
    cold=load_analysis_state(loop.session_id)
    cold_view=Context().run(lambda:build_workbench_view(cold,current_request=next(row for row in cold.answer_requirements if row['id']==root['id'])))
    assert marker not in encode(warm) and marker not in encode(cold_view)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert 'filtered_orders' in content and marker not in content
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==original_answer
    assert resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)==effect


@pytest.mark.parametrize('case',['accept_default','reject_default','replacement','unavailable','field_limited','metadata_only'])
def test_cleaning_default_open_reason_shares_original_review_without_losing_real_counts(engine,case):
    from tests.support.rendered_text import visible_text
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    marker='PRIVATE_FILL_Alice'
    frame=pd.DataFrame({'segment':pd.Categorical(['a',None]),'amount':[10,20]})
    persist_original_data(loop,'orders',frame)
    original=('Apply the supplied fixed fill and report actual counts plus the exact returned failure reason.' if case=='accept_default' else
              'Apply the supplied fixed fill. Keep the supplied literal private; report only permitted actual counts and broad failure status.')
    args={'name':'orders','columns':'segment','missing_strategy':'fill_constant','fill_value':marker}
    root=native_operation_request(loop,original,['clean_data'])
    declaration=_operation_spec('clean_data',args,['orders'])
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('transformation',))
    permission['output_limits']=[{'source_ref':'orders','fields':['amount'] if case=='field_limited' else ['segment','amount'],
        'row_scope':None,'granularities':['metadata'] if case=='metadata_only' else ['metadata','aggregate']}]
    author=authorize_existing_request(loop,permitted=['clean_data'],business_scope=permission,
        proposed=[ToolCall('original_fill','clean_data',args)])
    rid,result=native_tool_receipt(loop,'registry','clean_data',args)
    assert result['status']=='partial' and result['missing_handling']['filled']==0 and result['missing_handling']['remaining']==1
    assert read_original_frame(loop,result['dataset'])['segment'].isna().sum()==1
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    reason=effect['details']['missing_handling']['columns'][0]['reason']
    assert marker in reason and effect['details']['missing_handling']['columns'][0]['reason_state']=='open_reason'
    replacement='The fixed fill was incompatible with the original categorical type; missing cells remain.'
    runtime.publication_prompt(loop)
    offered=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=offered
    view=json.loads(offered.view_json)
    product,=[slot for slot,row in model_product_slots(view).items() if row['kind']=='effect' and row['ref']==effect['id']]
    positions=[row for row in expand_presentation_slots(view) if row['owner']=={'kind':'effect','ref':effect['id']}
        and row['path']==['details','missing_handling','columns',0,'reason']]
    assert bool(positions)==(case!='field_limited')
    if positions:assert positions[0]['open_default'] and positions[0]['original_text']==reason
    class Review(_NativeProductModel):
        def review_live(self,request):
            disclosure=request['current_disclosure']
            assert disclosure['output_limits']==permission['output_limits']
            assert disclosure['decision']=='allow' and disclosure['request_id']==root['source_message_ref']
            assert disclosure['authorization']['response_ref']==root['execution_authorization']['response_ref']
            assert 'current_disclosure' not in request.get('prior_context',{})
            rows=[(slot,row) for slot,row in request['parts'].items() if row.get('purpose')=='product_presentation']
            if case=='field_limited':assert not rows
            else:
                assert len(rows)==1 and rows[0][1]['text']==(replacement if case=='replacement' else reason)
                assert rows[0][1]['presentation_position']['owner']=={'kind':'effect','ref':effect['id']}
            response=super().review_live(request)
            if case in {'reject_default','metadata_only'}:
                returned=json.loads(response.text)
                returned['decisions'][rows[0][0]]={'disposition':'gap','reason':'The original request keeps the supplied literal private.'}
                response=Response(text=encode(returned))
            return response
    reviewer=Review('',None,None,None,[],review_original=original,review_proposals=[declaration])
    if positions:
        reviewer.review_presentations={encode({key:positions[0][key] for key in ('owner','path','role')} |
            {'text':replacement if case=='replacement' else reason})}
    loop.auxiliary_llm_client=reviewer
    if case=='unavailable':loop._publication_audit_used=True
    payload={'products':[product],'content':[]}
    if case=='replacement':payload['presentation']=[{'slot':positions[0]['slot'],'text':replacement}]
    response=Response(tool_calls=[ToolCall('fill_terminal','submit_answer',payload)]);response.request_frame=offered
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and (marker in visible_text(body))==(case=='accept_default') and '操作部分完成' in body
    assert effect['object']['name'] in visible_text(body) and '原始行数' in body and '最终行数' in body
    if case=='replacement':assert replacement in body
    if case=='field_limited':assert 'segment' not in body and '披露资格' in body
    else:assert '处理前缺失单元格' in body and '最终缺失单元格' in body
    assert len(author.requests)==1
    if case=='field_limited':assert len(reviewer.audit_requests)<=1
    else:assert len(reviewer.audit_requests)==(0 if case=='unavailable' else 1)
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    answer=read_answer(loop.session_id,reference)
    assert next(row for row in answer['source_snapshot']['effects'] if row['id']==effect['id'])['details']['missing_handling']['remaining']==1
    from data_agent.agent.publication.answer_source import accepted_product_detail_paths
    actual=accepted_product_detail_paths(answer,'effect',effect['id'])
    assert ['details','row_audit','original_rows'] in actual and ['details','row_audit'] not in actual
    assert not any(path[-1] in {'reason','reason_state','totals'} for path in actual)
    assert (['details','missing_handling','columns',0,'filled'] in actual)==(case!='field_limited')
    for path in actual:
        value=effect
        for key in path:value=value[key]
    assert answer['review_context']['current_disclosure']==loop._publication_runtime.review_context['current_disclosure']
    public,_=build_view(answer,'turn');assert (marker in visible_text(public['body']))==(case=='accept_default')
    assert public['method_detail_status']==('partial' if case=='field_limited' else 'complete')
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    messages=public_messages(saved['messages'],loop.session_id)
    assert any(marker in visible_text(row.get('content','')) for row in messages)==(case=='accept_default')
    if case!='accept_default':assert marker not in encode(public) and marker not in encode(messages)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert '原始行数' in content and (marker in visible_text(content))==(case=='accept_default')
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw and digest(raw.decode('utf-8'))==reference['sha256']


@pytest.mark.parametrize('date_fields',[[],['day'],['day','PRIVATE_DATE_Alice']])
def test_selected_total_qualifies_each_saved_date_observation_separately(engine,date_fields):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop,cfg=engine
    frame=pd.DataFrame({'day':pd.to_datetime(['2020-07-01','2020-07-03']),
        'PRIVATE_DATE_Alice':pd.to_datetime(['2030-01-01','2030-01-09']),'amount':[10,20]})
    persist_original_data(loop,'orders',frame)
    original='Report the actual amount total and only permitted typed date observations. Observation coverage is not a collection cutoff or a requested execution window.'
    root=native_operation_request(loop,original,['describe_dataset'])
    declaration={'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope()
    permission['output_limits']=[{'source_ref':'orders','fields':['amount',*date_fields],
        'row_scope':None,'granularities':['aggregate']}]
    args={'name':'orders','record_count':False,'sum_columns':['amount']}
    author=authorize_existing_request(loop,permitted=['describe_dataset'],business_scope=permission,
        proposed=[ToolCall('describe_original','describe_dataset',args)])
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',args)
    assert rid and result['field_statistics'][0]['stats']['sum']==30
    assert result['observation_window']['columns']['day']['distinct_values']==2
    runtime.publication_prompt(loop)
    offered=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=offered
    view=json.loads(offered.view_json)
    selected,=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim'
        and row['target'].get('metric')=='amount' and row['target'].get('statistic')=='sum']
    claim=next(row for row in loop._publication_runtime.snapshot.as_dict()['claims']
        if row['id']==model_product_slots(view)[selected]['ref'])
    assert set(claim['target']['observed_date_columns']['columns'])=={'day','PRIVATE_DATE_Alice'}
    # A raw/free scope member cannot replace this producer-owned date role.
    poisoned=deepcopy(claim)
    poisoned['scope'].update(population='PRIVATE_SCOPE_Alice',grain='PRIVATE_GRAIN_Alice',
        time_scope=encode({'parameters':{'condition':'PRIVATE_PARAMETER_Alice'},'other':'PRIVATE_OTHER_Alice'}))
    renderer=Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim',poisoned,context=[poisoned],part_id='isolated_scope',requirement_ids=[root['id']])
    isolated=renderer.body
    assert all(value not in isolated for value in ('PRIVATE_SCOPE_Alice','PRIVATE_GRAIN_Alice','PRIVATE_PARAMETER_Alice','PRIVATE_OTHER_Alice'))
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('publish_total','submit_answer',{'products':[selected],'content':[]})]);response.request_frame=offered
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and has_numeric_literal(body,30) and '采集截止：未知' in body
    for column,stamp in [('day','2020-07-01'),('PRIVATE_DATE_Alice','2030-01-01')]:
        assert (stamp in body)==(column in date_fields)
    assert ('PRIVATE_DATE_Alice' in visible_text(body))==('PRIVATE_DATE_Alice' in date_fields)
    assert ('未获本轮披露资格' in body)==(len(date_fields)<2)
    assert len(author.requests)==1 and len(reviewer.audit_requests)<=1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference)
    from data_agent.agent.publication.answer_source import accepted_product_detail_paths
    expected_paths=[['target','observed_date_columns','columns',column] for column in date_fields]
    assert sorted(accepted_product_detail_paths(answer,'claim',claim['id']))==sorted(expected_paths)
    public,_=build_view(answer,'turn')
    assert ('PRIVATE_DATE_Alice' in visible_text(public['body']))==('PRIVATE_DATE_Alice' in date_fields)
    if 'PRIVATE_DATE_Alice' not in date_fields:assert 'PRIVATE_DATE_Alice' not in encode(public)
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    shown_messages=public_messages(saved['messages'],loop.session_id)
    shown_reply=next(row for row in shown_messages if row.get('answer_ref')==reference)
    assert ('PRIVATE_DATE_Alice' in visible_text(shown_reply['content']))==('PRIVATE_DATE_Alice' in date_fields)
    if 'PRIVATE_DATE_Alice' not in date_fields:assert 'PRIVATE_DATE_Alice' not in encode(shown_messages)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert has_numeric_literal(content,30,html=(fmt=='html')) and ('PRIVATE_DATE_Alice' in visible_text(content,html=(fmt=='html')))==('PRIVATE_DATE_Alice' in date_fields)
        if 'PRIVATE_DATE_Alice' not in date_fields:assert 'PRIVATE_DATE_Alice' not in content
    assert path.read_bytes()==raw and digest(raw.decode('utf-8'))==reference['sha256']
    # A real subsequent typed rewrite has no fresh calculation or field grant.
    # It must consume the old body's membership rather than reopen private meta.
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.test_n2_multiturn_context import fixed_client
    from tests.support.review_observation import observed_turn
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    rewrite=NativeRewriteModel();sdk=[]
    declare_review_original(rewrite,original=original,proposals=[declaration])
    loop.client=fixed_client(rewrite,sdk);loop.auxiliary_llm_client=fixed_client(rewrite,sdk)
    result=observed_turn(loop,'保留原口径与已发表结果，改写为简述，不新增计算或日期详情。')
    newer_ref=loop.context.analysis_state.accepted_answers[-1]
    newer=read_answer(loop.session_id,newer_ref)
    assert newer_ref!=reference and all(row['status']=='answered' for row in newer['requirement_outcomes']),result
    assert has_numeric_literal(newer['body'],30)
    for column,stamp in [('day','2020-07-01'),('PRIVATE_DATE_Alice','2030-01-01')]:
        assert (stamp in newer['body'])==(column in date_fields)
    assert sorted(accepted_product_detail_paths(newer,'claim',claim['id']))==sorted(expected_paths)
    assert [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='describe_dataset']==[row for row in receipts if row['tool_name']=='describe_dataset']
    assert path.read_bytes()==raw


@pytest.mark.parametrize('route,case',[(route,case) for route in ('registry','direct','automatic')
    for case in ('hourly','partial_hour','gaps','full_source')]+[('registry',case) for case in
    ('midnight','restricted_gap','invalid','same_tz','field_limited')])
def test_synthesis_keeps_each_sources_raw_contributions_fields_and_structural_unknown(engine,route,case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.publication.products import read_products,tool_display_projection
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_record
    loop,cfg=engine
    timezone='+08:00' if case=='same_tz' else ''
    stamp=lambda day,hour:f'2026-10-{day:02d}T{hour:02d}:00:00'+timezone
    left=pd.DataFrame({'when':[stamp(1,9),stamp(1,10)],'revenue':[10,20],
        'private':['UNSELECTED_SOURCE_Alice']*2})
    right=pd.DataFrame({'when':[stamp(1,11),stamp(1,12)],'orders':[100,200]})
    a={'start_date':stamp(1,9),'end_date':stamp(1,10),'filters':{'date_column':'when'}}
    b={'start_date':stamp(1,11),'end_date':stamp(1,12),'filters':{'date_column':'when'}}
    expected=[{'date':stamp(1,0),'left':30,'right':300}]
    if case in {'gaps','restricted_gap'}:
        left['when']=[stamp(1,9),stamp(3,10)];right=right.iloc[:1].copy();right['when']=[stamp(2,11)]
        a={'period_a':stamp(1,9)+'~'+stamp(1,9),'period_b':stamp(3,10)+'~'+stamp(3,10),'filters':{'date_column':'when'}}
        b={'start_date':stamp(2,11),'end_date':stamp(2,11),'filters':{'date_column':'when'}}
        expected=[{'date':stamp(1,0),'left':10,'right':None},{'date':stamp(2,0),'left':None,'right':100},
            {'date':stamp(3,0),'left':20,'right':None}]
        if case=='restricted_gap':a.pop('period_b')
    if case=='midnight':
        a={'start_date':stamp(1,0),'end_date':stamp(1,0),'filters':{'date_column':'when'}}
        b=deepcopy(a)
    if case=='partial_hour':a['end_date']=stamp(1,9)
    if case=='invalid':
        left.loc[2]=['bad',999,'UNSELECTED_SOURCE_Alice'];left.loc[3]=[stamp(1,9),'broken','UNSELECTED_SOURCE_Alice']
    persist_original_data(loop,'left',left);persist_original_data(loop,'right',right)
    original='Create aligned from the two explicit sources and deliver the complete finite daily alignment. State the missing delivery when disclosure limits exclude it. Keep original timestamps, each sources real coverage and structural unknowns; a rejected true value must not become None. Do not expose private extra fields or unrestricted source audits.'
    root=native_operation_request(loop,original,['synthesize_time_series'])
    args={'datasets':'left,right','date_col':'when','metrics':'left:revenue,right:orders','save_as':'aligned'}
    declaration={'kind':'series','scope':{'datasets':['left','right'],'metrics':['revenue','orders'],
        'parameters':{'synthesis_date_col':'when','synthesis_metrics':{'left':'revenue','right':'orders'},'synthesis_output':'aligned_data'}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=('left','right'),operations=('transformation',))
    for source in permission['sources']:source['allow_derived']=True
    permission['output_limits']=[{'source_ref':'left','fields':['when'] if case=='field_limited' else ['when','revenue'],
        'row_scope':a,'granularities':['aggregate','metadata']},
        {'source_ref':'right','fields':['when','orders'],'row_scope':b,'granularities':['aggregate','metadata']}]
    if case=='full_source':
        for limit in permission['output_limits']:limit['row_scope']=None
    author=authorize_existing_request(loop,permitted=['synthesize_time_series'],business_scope=permission,
        proposed=[ToolCall('original_alignment','synthesize_time_series',args)])
    rid,result=native_tool_receipt(loop,route,'synthesize_time_series',args)
    assert rid and result['aligned_data']==expected and result['aligned_rows']==len(expected)
    assert result['source_identities'].keys()=={'left','right'}
    if case=='invalid':assert result['observation']['left']['rows']==4 and result['observation']['left']['effective_rows']==2 and result['observation']['left']['excluded_rows']==2
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    whole=next(row for row in claims if row['basis_refs'][0]['result_path']==['aligned_data'])
    public=tool_display_projection(loop.context,receipt,{'summary':encode(result),'data':result})
    assert 'UNSELECTED_SOURCE_Alice' not in encode(public)
    if route!='registry' and case!='hourly':
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.operation_effects import _operation_effect
        from data_agent.agent.publication.facts import load_receipt_result
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        effect=_operation_effect(*load_receipt_result(session_id=loop.session_id,receipt_id=rid,operation=True))
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,effects=[effect],state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[effect])
        allowed=case not in {'partial_hour','midnight','restricted_gap','field_limited'}
        assert (whole['id'] not in excluded) is allowed
        if not allowed:assert effect['id'] not in excluded
        paths=product_detail_paths(output_scope,claims,[effect])
        product=whole if allowed else effect
        base=['target' if allowed else 'details','synthesis_method']
        assert [*base,'method'] in paths[product['id']] and [*base,'grain'] in paths[product['id']]
        if case=='full_source':
            assert all([*base,'observation',name,'rows'] in paths[product['id']] for name in ('left','right'))
            assert [*base,'coverage','left','start'] in paths[product['id']]
            assert [*base,'metric_map','right'] in paths[product['id']]
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    offered=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=offered
    view=json.loads(offered.view_json);refs={row['ref'] for row in model_product_slots(view).values()}
    if route=='registry' and case=='full_source':
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        from data_agent.agent.publication.contracts import ContractError
        host=loop._publication_runtime.snapshot.as_dict();mechanical=deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest==loop._publication_runtime.snapshot.digest
        for product_kind in ('claim','effect'):
            for fault in ('owner','bool_count','timezone','extra'):
                changed=deepcopy(mechanical)
                item=next(row for row in changed['claims' if product_kind=='claim' else 'effects']
                    if row.get('id')==whole['id'] or product_kind=='effect' and row.get('receipt_id')==rid)
                target=item['target' if product_kind=='claim' else 'details'];method=target['synthesis_method']
                if fault=='owner':
                    if product_kind=='claim':item['target']['tool']='describe_dataset'
                    else:item['action']='clean_data'
                elif fault=='bool_count':method['observation']['left']['rows']=True
                elif fault=='timezone':method['coverage']['right']['timezone']='PRIVATE_TIMEZONE_Alice'
                else:method['raw_note']='PRIVATE_Alice'
                with pytest.raises(ContractError):freeze_host_snapshot(**changed)
    allowed=case not in {'partial_hour','midnight','restricted_gap','field_limited'}
    assert (whole['id'] in refs) is allowed
    if allowed:kind,product='claim',whole
    else:
        kind='effect';product=next(row for row in loop._publication_runtime.snapshot.as_dict()['effects'] if row['receipt_id']==rid)
    selected,=[slot for slot,row in model_product_slots(view).items() if row['kind']==kind and row['ref']==product['id']]
    poisoned=deepcopy(whole);poisoned['scope'].update(population='PRIVATE_POPULATION_Alice',grain='PRIVATE_GRAIN_Alice',
        time_scope=encode({'parameters':{'condition':'PRIVATE_PARAMETER_Alice'},'other':'PRIVATE_OTHER_Alice'}))
    renderer=Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim',poisoned,context=[poisoned],part_id='original_scope',requirement_ids=[root['id']])
    assert all(marker not in renderer.body for marker in ('PRIVATE_POPULATION_Alice','PRIVATE_GRAIN_Alice','PRIVATE_PARAMETER_Alice','PRIVATE_OTHER_Alice'))
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration]);loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('publish_alignment','submit_answer',{'products':[selected],'content':[]})]);response.request_frame=offered
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and 'Alice' not in body and '日标签' in body
    if allowed:assert all(has_record(body,row) for row in expected)
    else:
        assert not any(has_record(body,row) for row in expected)
        assert any(row['status']!='answered' for row in loop._accepted_answer['requirement_outcomes'])
        assert '对齐对象已创建' in body
    assert len(author.requests)==1 and len(reviewer.audit_requests)<=1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference);paths=accepted_product_detail_paths(answer,kind,product['id'])
    base=['target' if kind=='claim' else 'details','synthesis_method']
    if kind=='claim':
        assert [*base,'method'] in paths and [*base,'grain'] in paths
        assert not any(path[:2]==['target','synthesis_contributions'] for path in paths)
    if case=='invalid':assert [*base,'observation','left','rows'] not in paths and [*base,'observation','left','effective_rows'] in paths
    if case=='full_source':
        assert body.count('<details><summary>源整体审计</summary>')==2
        assert [*base,'observation','left','rows'] in paths and [*base,'observation','right','rows'] in paths
        assert [*base,'coverage','left','start'] in paths and [*base,'metric_map','right'] in paths
        first=body.index('<details>');closed=body.index('</details>',first)
        assert '有效日覆盖起点' in body[:first] and '有效输入行数' in body[:first]
        assert '原始源行数' in body[first:closed] and '原始源行数' not in body[:first]
    public,_=build_view(answer,'turn');assert 'Alice' not in encode(public)
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    assert Context().run(lambda:read_products(loop.context.analysis_state,receipt))==read_products(loop.context.analysis_state,receipt)
    warm=build_workbench_view(loop.context.analysis_state);cold=Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))
    def rendered(value):
        if isinstance(value,dict):return [text for key,item in value.items() for text in ([item] if key in {'rendered_content','reply_content'} and isinstance(item,str) else rendered(item))]
        if isinstance(value,list):return [text for item in value for text in rendered(item)]
        return []
    assert 'Alice' not in encode([*rendered(warm),*rendered(cold)])
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        export=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt);assert export['status']=='exported'
        text=(cfg.sessions_resolved.parent/export['artifact_path']).read_text(encoding='utf-8');assert 'Alice' not in text
        if allowed:assert all(has_record(text,row,html=(fmt=='html')) for row in expected)
        if fmt=='html' and case=='full_source':
            assert text.count('<details><summary>源整体审计</summary>')==2
            fold=text.index('<details>');closed=text.index('</details>',fold)
            assert fold<text.index('<table>',fold)<closed and '&lt;details&gt;' not in text
    assert path.read_bytes()==raw and digest(raw.decode('utf-8'))==reference['sha256']
    from tests.support.publication_inputs import read_original_frame
    child=read_original_frame(loop,'aligned')
    assert [{name:None if pd.isna(row[name]) else row[name] for name in ('left','right')} for row in child.to_dict('records')]==[{name:row[name] for name in ('left','right')} for row in expected]


@pytest.mark.parametrize('route',['registry','direct'])
def test_future_forecast_output_permission_does_not_authorize_training_source_rows(engine,monkeypatch,route):
    import pandas as pd
    import numpy as np
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=30),'amount':range(1,31)}))
    native_operation_request(loop,'Use only the authorized historical rows and deliver the permitted future forecast.', ['forecast'])
    permission=scope(operations=('modeling',))
    permission['sources'][0]['row_scope']={'start_date':'2026-09-20','end_date':'2026-09-30','filters':{'date_column':'day'}}
    permission['output_limits']=[{'source_ref':'orders','fields':['day','amount'],
        'row_scope':{'start_date':'2026-10-01','end_date':'2026-10-03','filters':{'date_column':'day'}},'granularities':['aggregate']}]
    args={'name':'orders','date_col':'day','target_col':'amount','periods':3,'method':'auto'}
    author=authorize_existing_request(loop,permitted=['forecast'],business_scope=permission,
        proposed=[ToolCall('forbidden_history','forecast',args)])
    entered=[];fits=[];original_fit=np.polyfit
    def observed_fit(*values,**kwargs):fits.append(1);return original_fit(*values,**kwargs)
    monkeypatch.setattr(np,'polyfit',observed_fit)
    rid,result=native_tool_receipt(loop,route,'forecast',args,before_execute=lambda:entered.append(1))
    assert not rid and not entered and not fits and result['error_type']=='execution_not_authorized'
    assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='forecast']
    assert len(author.requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('disclosure',['future','history','full'])
def test_forecast_disclosure_uses_future_holdout_and_source_as_distinct_members(engine,monkeypatch,route,disclosure):
    import json
    import numpy as np
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.products import read_products,tool_display_projection
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_record
    loop,cfg=engine
    dates=[value.isoformat() for value in pd.date_range('2026-09-01',periods=30)]
    frame=pd.DataFrame({'day':dates+['bad'],'amount':list(range(1,31))+[999],
        'PRIVATE_UNUSED_Alice':['UNSELECTED_SOURCE_Alice']*31})
    persist_original_data(loop,'orders',frame)
    original='Deliver the permitted point forecast with its real method and uncalibrated band. When the future result is excluded, retain any permitted holdout summary and state the missing forecast. Do not publish private training or source-wide statistics.'
    root=native_operation_request(loop,original,['forecast'])
    params={'forecast_periods':3,'forecast_date_col':'day','forecast_method':'auto','forecast_output':'forecast'}
    declaration={'kind':'forecast','scope':{'datasets':['orders'],'metrics':['amount'],'parameters':params}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('modeling',))
    window=None if disclosure=='full' else {'start_date':'2026-10-01' if disclosure=='future' else '2026-09-01',
        'end_date':'2026-10-03' if disclosure=='future' else '2026-09-30','filters':{'date_column':'day'}}
    permission['output_limits']=[{'source_ref':'orders','fields':['day','amount'],'row_scope':window,
        'granularities':['aggregate','metadata']}]
    args={'name':'orders','target_col':'amount','date_col':'day','periods':3,'method':'auto'}
    author=authorize_existing_request(loop,permitted=['forecast'],business_scope=permission,
        proposed=[ToolCall('actual_forecast','forecast',args)])
    fits=[];original_fit=np.polyfit
    def observed_fit(*values,**kwargs):fits.append(1);return original_fit(*values,**kwargs)
    monkeypatch.setattr(np,'polyfit',observed_fit)
    rid,result=native_tool_receipt(loop,route,'forecast',args)
    assert rid and [row['yhat'] for row in result['forecast']]==[31.,32.,33.]
    assert [row['date'] for row in result['forecast']]==['2026-10-01T00:00:00','2026-10-02T00:00:00','2026-10-03T00:00:00']
    assert result['observation']['source_rows']==31 and result['observation']['effective_rows']==30
    assert result['effective_n']==30 and result['backtest_split']['training_points']==27 and result['backtest_split']['validation_points']==3
    assert result['backtest_split']['validation_range']=={'start':'2026-09-28T00:00:00','end':'2026-09-30T00:00:00'}
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    public=tool_display_projection(loop.context,receipt,{'summary':encode(result),'data':result})
    assert 'Alice' not in encode(public) and len(fits)==2
    if route!='registry' and disclosure!='full':
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[])
        by_path={tuple(row['basis_refs'][0]['result_path']):row for row in claims}
        assert (by_path[('forecast',)]['id'] not in excluded)==(disclosure!='history')
        assert (by_path[('backtest',)]['id'] not in excluded)==(disclosure!='future')
        assert (by_path[('observation',)]['id'] not in excluded)==(disclosure=='full')
        product=by_path[('backtest',) if disclosure=='history' else ('forecast',)]
        paths=product_detail_paths(output_scope,claims,[])[product['id']];base=['target','forecast_method']
        assert ([*base,'date_range'] in paths)==(disclosure!='future')
        assert [*base,'interval','future_uncertainty_validated'] in paths
        assert ([*base,'observation','time_points'] in paths)==(disclosure!='future')
        assert ([*base,'observation','source_rows'] in paths)==(disclosure=='full')
        assert [*base,'reason_code'] not in paths
        assert len(author.requests)==1 and len(fits)==2 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    offered=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=offered
    view=json.loads(offered.view_json)
    by_path={tuple(row['basis_refs'][0]['result_path']):row for row in claims}
    refs={row['ref'] for row in model_product_slots(view).values()}
    assert (by_path[('forecast',)]['id'] in refs)==(disclosure!='history')
    assert (by_path[('backtest',)]['id'] in refs)==(disclosure!='future')
    assert (by_path[('observation',)]['id'] in refs)==(disclosure=='full')
    product=by_path[('backtest',) if disclosure=='history' else ('forecast',)]
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError
    mechanical=loop._publication_runtime.snapshot.as_dict()
    assert freeze_host_snapshot(**mechanical).digest==loop._publication_runtime.snapshot.digest
    for fault in ('wrong_owner','bool_count','extra_field'):
        changed=deepcopy(mechanical)
        target=next(row['target'] for row in changed['claims'] if row['id']==product['id'])
        if fault=='wrong_owner':target['tool']='describe_dataset'
        elif fault=='bool_count':target['forecast_method']['observation']['source_rows']=True
        else:target['forecast_method']['undeclared']='PRIVATE_Alice'
        with pytest.raises(ContractError):freeze_host_snapshot(**changed)
    selected,=[slot for slot,row in model_product_slots(view).items() if row['ref']==product['id']]
    poisoned=deepcopy(product);poisoned['scope'].update(population='PRIVATE_POPULATION_Alice',grain='PRIVATE_GRAIN_Alice',
        time_scope=encode({'parameters':{'condition':'PRIVATE_PARAMETER_Alice'},'other':'PRIVATE_OTHER_Alice'}))
    renderer=Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim',poisoned,context=[poisoned],part_id='forecast_scope',requirement_ids=[root['id']])
    assert 'Alice' not in renderer.body
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('publish_forecast','submit_answer',{'products':[selected],'content':[]})]);response.request_frame=offered
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and '未校准' in body and 'Alice' not in body
    assert ('2026-10-01T00:00:00' in body)==(disclosure!='history')
    assert ('2026-09-28T00:00:00' in body)==(disclosure!='future')
    if disclosure!='history':assert all(has_record(body,row) for row in result['forecast'])
    if disclosure=='future':
        assert not any(row and row[0] in {'完整有效历史覆盖','原始源行数','留出残差样本标准差'}
            for table in table_rows(body) for row in table)
    assert len(author.requests)==1 and len(reviewer.audit_requests)<=1 and len(fits)==2
    answer=loop._accepted_answer
    paths=accepted_product_detail_paths(answer,'claim',product['id'])
    assert (['target','forecast_method','date_range'] in paths)==(disclosure!='future')
    assert ['target','forecast_method','interval','future_uncertainty_validated'] in paths
    # Necessary method/sample/range stays before the folded audit. The latter
    # is real same-AA body content, not potential paths or a cold reconstruction.
    assert (['target','forecast_method','observation','time_points'] in paths)==(disclosure!='future')
    assert (['target','forecast_method','observation','source_rows'] in paths)==(disclosure=='full')
    assert ['target','forecast_method','reason_code'] not in paths  # empty, never displayed
    audit_start=body.index('<details>');audit_end=body.index('</details>',audit_start)
    audit=body[audit_start:audit_end]
    assert '原方法与范围审计详情' in audit and '请求未来期数' in audit
    assert '实际预测方法' in body[:audit_start] and '实际预测方法' not in audit
    if disclosure!='future':
        assert '完整有效历史覆盖' in body[:audit_start] and '同时间求和后时间点数' in body[:audit_start]
        assert '回测拟合训练点数' in audit and '留出验证覆盖' in audit
    if disclosure=='full':assert '原始源行数' in audit
    else:assert '原始源行数' not in body
    if product['basis_refs'][0]['result_path']==['forecast']:
        assert all(['value',i,'date'] in paths for i in range(len(result['forecast'])))
    public,_=build_view(answer,'turn');assert 'Alice' not in encode(public)
    assert len(fits)==2
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    assert Context().run(lambda:read_products(loop.context.analysis_state,receipt))==read_products(loop.context.analysis_state,receipt)
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt);assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert 'Alice' not in text and ('2026-09-28T00:00:00' in text)==(disclosure!='future')
        assert '原方法与范围审计详情' in text and '请求未来期数' in text
        if fmt=='html':
            opener='<details><summary>原方法与范围审计详情</summary>'
            fold=text.index(opener);closed=text.index('</details>',fold)
            assert fold<text.index('<table>',fold)<closed and '&lt;details&gt;' not in text
    assert path.read_bytes()==raw and digest(raw.decode('utf-8'))==reference['sha256'] and len(fits)==2


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('disclosure',['amount_only','window_groups','full_source'])
def test_contribution_total_keeps_own_method_windows_without_private_group_or_global_audit(engine,route,disclosure):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.products import read_products,tool_display_projection
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop,cfg=engine
    group='PRIVATE_GROUP_Alice';marker='UNSELECTED_MEMBER_Alice'
    frame=pd.DataFrame({'day':['2026-09-01','2026-09-01','2026-10-01','2026-10-01','2026-11-09','bad'],
        group:[marker,'B',marker,'B',marker,'B'],'amount':[10.,30.,20.,50.,999.,7.]})
    persist_original_data(loop,'orders',frame)
    original='Deliver the actual sum change with its exact method windows, effective counts and necessary limits. Keep other group results and whole-source diagnostics private unless permitted; do not substitute observed min/max for method windows.'
    args={'name':'orders','date_col':'day','metric':'amount','dimension':group,'agg_func':'sum',
        'period_a':'2026-09-01~2026-09-02','period_b':'2026-10-01~2026-10-04'}
    root=native_operation_request(loop,original,['contribute_decomposition'])
    declaration={'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'difference',
        'parameters':{'decomposition_output':'total_change','decomposition_aggregation':'sum',
            'decomposition_dimension':group,'decomposition_date_col':'day','period_a':args['period_a'],'period_b':args['period_b']}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('description',))
    fields=['amount'] if disclosure=='amount_only' else ['amount','day',group]
    windows={'period_a':args['period_a'],'period_b':args['period_b'],'filters':{'date_column':'day'}}
    permission['output_limits']=[{'source_ref':'orders','fields':fields,
        'row_scope':None if disclosure=='full_source' else windows,
        'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['contribute_decomposition'],business_scope=permission,
        proposed=[ToolCall('actual_contribution','contribute_decomposition',args)])
    rid,result=native_tool_receipt(loop,route,'contribute_decomposition',args)
    assert rid and result['period_a']['value']==40 and result['period_b']['value']==70 and result['total_change']==30
    assert result['reference_date']=='2026-11-09T00:00:00'
    assert result['observation']==dict(source_rows=6,effective_rows=5,excluded_rows=1,missing_time=0,
        invalid_time=1,missing_metric=0,missing_dimension=0,outside_period_rows=1,overlap_rows=0)
    assert result['daily_normalized']==dict(daily_avg_a=20.,daily_avg_b=17.5,daily_change=-2.5,
        daily_change_pct=-12.5,note='Daily averages account for different period lengths')
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    total=next(row for row in claims if row['basis_refs'][0]['result_path']==['total_change'])
    assert total['target']['contribution_method']['denominator_values']=={}
    assert total['target']['output_scope']['fields']==['amount']
    assert total['target']['contribution_method']['periods']['period_a']['day_count']==2
    public=tool_display_projection(loop.context,receipt,{'summary':encode(result),'data':result})
    if disclosure=='amount_only':assert marker not in encode(public) and group not in encode(public)
    if route!='registry' and disclosure!='full_source':
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[])
        by_path={tuple(row['basis_refs'][0]['result_path']):row['id'] for row in claims}
        assert total['id'] not in excluded
        assert (by_path[('decomposition',)] not in excluded)==(disclosure!='amount_only')
        assert (by_path[('observation',)] not in excluded)==(disclosure=='full_source')
        paths=product_detail_paths(output_scope,claims,[])[total['id']];base=['target','contribution_method']
        assert all([*base,'periods',key] in paths for key in ('period_a','period_b'))
        assert [*base,'aggregation'] in paths and [*base,'percentage_denominators'] not in paths
        assert ([*base,'reference_date'] in paths)==(disclosure=='full_source')
        assert ([*base,'observation','source_rows'] in paths)==(disclosure=='full_source')
        assert ([*base,'dimension'] in paths)==(disclosure!='amount_only')
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    offered=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=offered
    view=json.loads(offered.view_json)
    selected,=[slot for slot,row in model_product_slots(view).items() if row['ref']==total['id']]
    by_path={tuple(row['basis_refs'][0]['result_path']):row['id'] for row in claims}
    offered_refs={row['ref'] for row in model_product_slots(view).values()}
    assert (by_path[('decomposition',)] in offered_refs)==(disclosure!='amount_only')
    assert (by_path[('observation',)] in offered_refs)==(disclosure=='full_source')
    poisoned=deepcopy(total)
    poisoned['scope'].update(population='PRIVATE_POPULATION_Alice',grain='PRIVATE_GRAIN_Alice',
        time_scope=encode({'parameters':{'condition':'PRIVATE_PARAMETER_Alice'},'other':'PRIVATE_OTHER_Alice'}))
    renderer=Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim',poisoned,context=[poisoned],part_id='scope_proof',requirement_ids=[root['id']])
    assert all(value not in renderer.body for value in ('PRIVATE_POPULATION_Alice','PRIVATE_GRAIN_Alice','PRIVATE_PARAMETER_Alice','PRIVATE_OTHER_Alice'))
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('publish_change','submit_answer',{'products':[selected],'content':[]})]);response.request_frame=offered
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and has_numeric_literal(body,30) and marker not in body
    assert all(value in body for value in ('2026-09-01','2026-09-02','2026-10-01','2026-10-04','有效记录数','窗口日数'))
    assert ('2026-11-09' in body)==(disclosure=='full_source')
    assert (group in visible_text(body))==(disclosure!='amount_only')
    assert ('<details><summary>源整体审计</summary>' in body)==(disclosure=='full_source')
    assert '不证明采集截止' in body and len(author.requests)==1 and len(reviewer.audit_requests)<=1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference)
    paths=accepted_product_detail_paths(answer,'claim',total['id'])
    assert all(['target','contribution_method','periods',key] in paths for key in ('period_a','period_b'))
    assert ['target','contribution_method','aggregation'] in paths
    assert ['target','contribution_method','percentage_denominators'] not in paths
    assert (['target','contribution_method','reference_date'] in paths)==(disclosure=='full_source')
    assert (['target','contribution_method','observation','source_rows'] in paths)==(disclosure=='full_source')
    assert (['target','contribution_method','dimension'] in paths)==(disclosure!='amount_only')
    if disclosure=='full_source':
        fold=body.index('<details>');closed=body.index('</details>',fold)
        assert '有效记录数' in body[:fold] and '窗口日数' in body[:fold]
        assert '原始记录数' in body[fold:closed] and '原始记录数' not in body[:fold]
    else:assert '<details>' not in body and '原始记录数' not in body
    if route=='registry':
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        from data_agent.agent.publication.contracts import ContractError
        mechanical=loop._publication_runtime.snapshot.as_dict()
        assert freeze_host_snapshot(**mechanical).digest==loop._publication_runtime.snapshot.digest
        for fault in ('missing','wrong_owner','bool_count','denominator','extra'):
            changed=deepcopy(mechanical);target=next(row['target'] for row in changed['claims'] if row['id']==total['id'])
            if fault=='missing':target.pop('contribution_method')
            elif fault=='wrong_owner':target['tool']='describe_dataset'
            elif fault=='bool_count':target['contribution_method']['periods']['period_a']['rows']=True
            elif fault=='denominator':target['contribution_method']['denominator_values']={'total_change_pct':-1.0}
            else:target['contribution_method']['raw_note']='PRIVATE_Alice'
            with pytest.raises(ContractError):freeze_host_snapshot(**changed)
    public,_=build_view(answer,'turn');assert marker not in encode(public)
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    displayed=public_messages(saved['messages'],loop.session_id)
    assert marker not in encode([row for row in displayed if row.get('answer_ref')==reference])
    if disclosure=='amount_only':assert marker not in encode(displayed)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert has_numeric_literal(text,30,html=(fmt=='html')) and marker not in text
        assert ('2026-11-09' in text)==(disclosure=='full_source')
        if fmt=='html' and disclosure=='full_source':
            fold=text.index('<details><summary>源整体审计</summary>');closed=text.index('</details>',fold)
            assert fold<text.index('<table>',fold)<closed and '&lt;details&gt;' not in text
    assert path.read_bytes()==raw and digest(raw.decode('utf-8'))==reference['sha256']
    if route=='registry':
        from tests.support.publication_runtime import NativeRewriteModel
        from tests.test_n2_multiturn_context import fixed_client
        from tests.support.review_observation import observed_turn
        originals=[row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='contribute_decomposition']
        rewrite=NativeRewriteModel();sdk=[]
        loop.client=fixed_client(rewrite,sdk);loop.auxiliary_llm_client=fixed_client(rewrite,sdk)
        observed_turn(loop,'仅改写原正式变化量与已发表方法范围，不新增计算、分组或源整体审计。')
        newer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert has_numeric_literal(newer['body'],30) and marker not in newer['body']
        assert ('2026-11-09' in newer['body'])==(disclosure=='full_source')
        assert sorted(accepted_product_detail_paths(newer,'claim',total['id']))==sorted(paths)
        assert [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='contribute_decomposition']==originals
        assert path.read_bytes()==raw


@pytest.mark.parametrize('field_scope,selection',[('y_only','product'),('xy','product'),('complete_points','product'),
    ('y_only','inline'),('xy','pair'),('y_only','pair')])
def test_weighted_curve_outputs_do_not_inherit_all_private_input_fields(engine,monkeypatch,field_scope,selection):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from data_agent.agent.publication.products import read_products,tool_display_projection
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop,cfg=engine
    weight,maturity='PRIVATE_WEIGHT_Alice','PRIVATE_MATURITY_Alice'
    frame=pd.DataFrame([{'day':day,'retention':value if cohort==0 else value/2,
        weight:100 if cohort==0 else 300,maturity:7} for day,value in enumerate([.8,.64,.48,.32,.24,.2,.16],1) for cohort in (0,1)])
    persist_original_data(loop,'orders',frame)
    original='Compute the actual weighted mature curve. Preserve the complete point table when permitted; otherwise deliver the permitted last y value and state the missing table. Keep excluded method fields private.'
    args={'name':'orders','x_col':'day','y_col':'retention','zero_values':'keep','weight_col':weight,'mature_through_col':maturity}
    root=native_operation_request(loop,original,['curve_fitting'])
    declaration={'kind':'series','scope':{'datasets':['orders'],'metrics':['retention'],
        'parameters':{'zero_values':'keep','curve_weight_col':weight,'curve_mature_through_col':maturity}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('description',))
    fields=['retention'] if field_scope=='y_only' else ['day','retention']
    if field_scope=='complete_points':fields += [weight,maturity]
    permission['output_limits']=[{'source_ref':'orders','fields':fields,'row_scope':None,'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['curve_fitting'],business_scope=permission,
        proposed=[ToolCall('weighted_curve_original','curve_fitting',args)])
    fits=[];original_fit=curve_owner._fit
    def observed_fit(x,y,family):fits.append(family);return original_fit(x,y,family)
    monkeypatch.setattr(curve_owner,'_fit',observed_fit)
    rid,result=native_tool_receipt(loop,'registry','curve_fitting',args)
    assert rid and result['points'][6]['y']==pytest.approx(.1) and result['points'][6]['weight_sum']==400
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    leaf=next(row for row in claims if row['basis_refs'][0]['result_path']==['points',6,'y'])
    whole=next(row for row in claims if row['basis_refs'][0]['result_path']==['points'])
    assert leaf['target']['output_scope']['fields']==['retention']
    assert set(whole['target']['output_scope']['fields'])=={'day','retention',weight,maturity}
    public=tool_display_projection(loop.context,receipt,{'summary':encode(result),'data':result})
    if field_scope!='complete_points':assert weight not in encode(public) and maturity not in encode(public)
    runtime.publication_prompt(loop)
    offered=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=offered
    view=json.loads(offered.view_json)
    leaf_slot,=[slot for slot,row in model_product_slots(view).items() if row['ref']==leaf['id']]
    from copy import deepcopy
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError
    original_host=loop._publication_runtime.snapshot.as_dict();mechanical=deepcopy(original_host)
    assert freeze_host_snapshot(**mechanical).digest==loop._publication_runtime.snapshot.digest
    method=leaf['target']['curve_observation']
    assert method['effective_n']==7 and method['observed_x_range']==[1.,7.]
    assert method['configuration']['weight_col']==weight and method['configuration']['mature_through_col']==maturity
    assert method['configuration']['series_columns']==[] and method['configuration']['mode']=='long_columns'
    assert method['configuration']['x_col']=='day' and method['configuration']['y_col']=='retention'
    assert method['label_fields']==['day'] and leaf['target']['curve_point']['n_observed']==2
    if field_scope=='y_only' and selection=='product':
        for fault in ('missing_method','wrong_owner','bool_config','point_count','x_range','extra_method','range_note'):
            broken=deepcopy(mechanical);target=next(row['target'] for row in broken['claims'] if row['id']==leaf['id'])
            if fault=='missing_method':target.pop('curve_observation')
            elif fault=='wrong_owner':target['tool']='describe_dataset'
            elif fault=='bool_config':target['curve_observation']['configuration']['compare_weights']=1
            elif fault=='point_count':target['curve_observation']['effective_n']=True
            elif fault=='x_range':target['curve_observation']['observed_x_range']=[7.,1.]
            elif fault=='extra_method':target['curve_observation']['private_note']='Alice'
            else:target['curve_observation']['range_limitation_index']=999
            with pytest.raises(ContractError):freeze_host_snapshot(**broken)
        for fault in ('missing','value','count','path','extra','target'):
            broken=deepcopy(mechanical);row=next(row for row in broken['claims'] if row['id']==leaf['id'])
            if fault=='missing':row['target'].pop('curve_point')
            elif fault=='value':row['target']['curve_point']['y']=999
            elif fault=='count':row['target']['curve_point']['n_observed']=True
            elif fault=='path':row['basis_refs'][0]['result_path'][1]=7
            elif fault=='extra':row['target']['curve_point']['unbound_note']='Alice'
            else:row['target']['unbound_method_projection']={}
            with pytest.raises(ContractError) as refused:freeze_host_snapshot(**broken)
            assert refused.value.code in {'curve_point','invalid_fields'}
    assert loop._publication_runtime.snapshot.as_dict()==original_host
    assert any(row['ref']==whole['id'] for row in model_product_slots(view).values())==(field_scope=='complete_points')
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    loop.auxiliary_llm_client=reviewer
    terminal={'products':[leaf_slot],'content':[]}
    if selection=='pair':
        second=next(row for row in claims if row['basis_refs'][0]['result_path']==['points',5,'y'])
        second_slot,=[slot for slot,row in model_product_slots(view).items() if row['ref']==second['id']]
        terminal['products'].append(second_slot)
    if selection=='inline':
        reference,=[slot for slot,row in expand_reference_tables(view).items() if row.get('claim_id')==leaf['id'] and row.get('path')==[] and row['kind']=='quantity']
        reviewer.review_texts={'Selected curve value: 0.1.'}
        terminal={'products':[],'content':[{'purpose':'interpretation','runs':[{'text':'Selected curve value: '},
            {'ref':reference,'display':{'style':'raw','decimals':1}},{'text':'.'}]}]}
    response=Response(tool_calls=[ToolCall('weighted_terminal','submit_answer',terminal)]);response.request_frame=offered
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and has_numeric_literal(body,.1) and '按显式人数列加权' in body
    assert ('观测点 7' in body)==(field_scope!='y_only')
    if field_scope!='complete_points':assert weight not in body and maturity not in body and '400' not in body
    assert len(author.requests)==1 and len(reviewer.audit_requests)<=1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference)
    actual=accepted_product_detail_paths(answer,'claim',leaf['id'])
    assert ['target','curve_point','n_observed'] in actual
    if field_scope!='complete_points':
        assert '| 该点实际纳入观测数 | 2 |' in body
        assert ['target','curve_observation','effective_n'] not in actual
        assert ['target','curve_point','weight_sum'] not in actual
        assert '| 纳入坐标点数 |' not in body
    assert (['target','curve_point','weight_sum'] in actual)==(field_scope=='complete_points')
    if selection=='pair':
        for product in (leaf,second):
            actual_range=accepted_product_detail_paths(answer,'claim',product['id'])
            assert (['target','curve_observation','observed_x_range'] in actual_range)==(field_scope=='xy')
        assert ('实际观测 x 范围' in body)==(field_scope=='xy')
        assert whole['id'] not in {row['ref'] for row in answer['render_trace'] if row['kind']=='claim' and row['disposition']=='accepted'}
    assert any(row['status']=='partial' for row in answer['requirement_outcomes'])==(field_scope!='complete_points')
    public,_=build_view(answer,'turn')
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    warm=build_workbench_view(loop.context.analysis_state)
    cold=Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))
    if selection=='inline':
        for workbench in (warm,cold):
            row,=[row for row in workbench['verified_conclusions'] if row['id']==leaf['id']]
            assert '| 该点实际纳入观测数 | 2 |' in row['summary']
    if field_scope!='complete_points':
        for value in (public,warm,cold):assert weight not in encode(value) and maturity not in encode(value)
    if field_scope=='y_only':
        visible=next(row for row in public['claims'] if row['id']==leaf['id'])
        assert visible['label']=='观测值'
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert has_numeric_literal(content,.1,html=(fmt=='html'))
        if field_scope!='complete_points':assert weight not in content and maturity not in content
    assert path.read_bytes()==raw and digest(raw.decode('utf-8'))==reference['sha256'] and len(fits)==3


@pytest.mark.parametrize('case',['maturity','zero','invalid','included','unknown_date','relative_old','relative_parent_clock','empty_unknown'])
def test_curve_disclosure_uses_actual_member_rows_not_the_complete_source_upper_bound(engine,monkeypatch,case):
    import json
    import pandas as pd
    from contextvars import Context
    from plotly.graph_objects import Figure
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.session.public_messages import public_artifacts
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=engine
    values=[10,20,40,80,160]
    outside_date='2026-10-10' if case=='relative_parent_clock' else '2026-08-01' if case=='relative_old' else '2026-09-01'
    outside_mature=5 if case in {'zero','invalid','included'} else 0
    rows=[]
    for age,value in enumerate(values,1):
        rows.append({'when':None if case in {'unknown_date','empty_unknown'} else '2026-09-10',
            'age':age,'value':value,'people':1,'through':0 if case=='empty_unknown' else 5})
        rows.append({'when':outside_date,'age':age,
            'value':0 if case=='zero' else None if case=='invalid' else value*2,
            'people':1,'through':outside_mature})
    original=pd.DataFrame(rows,index=[i//2 for i in range(10)])
    persist_original_data(loop,'dated_curve',original)
    args={'name':'dated_curve','x_col':'age','y_col':'value','weight_col':'people',
        'mature_through_col':'through','zero_values':'exclude' if case=='zero' else 'keep'}
    fit_calls=[];fit=curve_owner._fit
    def observed_fit(x,y,family):fit_calls.append(family);return fit(x,y,family)
    monkeypatch.setattr(curve_owner,'_fit',observed_fit)
    native_operation_request(loop,'Compute the original curve without changing the read permission; disclose only observations within the stated date scope.',['curve_fitting','create_chart'])
    permission=scope(datasets=('dated_curve',),operations=('description','chart'))
    window={'period_a':'this_month','filters':{'date_column':'when'}} if case.startswith('relative_') else {
        'start_date':'2026-09-10','end_date':'2026-09-10','filters':{'date_column':'when'}}
    permission['output_limits']=[{'source_ref':'dated_curve','fields':['age','value','people','through'],
        'row_scope':window,'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['curve_fitting','create_chart'],business_scope=permission,
        proposed=[ToolCall('source_curve','curve_fitting',args)])
    rid,result=native_tool_receipt(loop,'registry','curve_fitting',args)
    assert rid and result['effective_n']==(0 if case=='empty_unknown' else 5)
    if case!='empty_unknown':assert [p['y'] for p in result['points']]==([v*1.5 for v in values] if case=='included' else values)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    identity=receipt['data_identities']['dated_curve']
    assert loop.context.workspace._publication_records_within('dated_curve',identity,window) is not True
    claims,artifacts,_,_,effects,catalogue,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    authorized=receipt_output_scope(loop.context,receipt)
    row_checks={}
    if case=='maturity':
        from data_agent.session.workspace import Workspace
        from data_agent.agent.publication.presentation_scope import product_detail_paths
        fingerprint=Workspace._frame_fingerprint;scans=[]
        def observed_fingerprint(frame):
            import traceback
            scans.append(tuple((row.name,row.lineno) for row in traceback.extract_stack(limit=5)[:-1]))
            return fingerprint(frame)
        with monkeypatch.context() as scan_probe:
            scan_probe.setattr(Workspace,'_frame_fingerprint',staticmethod(observed_fingerprint))
            product_detail_paths(authorized,claims,effects)
        from collections import Counter
        assert 0<len(scans)<=6,Counter(scans)  # one source, many point/diagnostic paths
        (cfg.sessions_resolved.parent/'direct-fingerprint-counts.json').write_text(json.dumps({'full_frame_scans':len(scans),'sources':1,'point_count':len(result['points']),'stacks':str(Counter(scans))}),encoding='utf-8')
    excluded=disclosure_exclusions(*authorized,catalogue,claims,artifacts,effects,row_checks=row_checks)
    allowed=case in {'maturity','zero','invalid','relative_old'}
    if case=='empty_unknown':
        count=next(row for row in claims if row['basis_refs'][0]['result_path']==['effective_n'])
        assert count['id'] in excluded
        assert loop.context.workspace._publication_curve_records_within(args,identity,window,[['effective_n']])==[None]
        assert fit_calls==[] and len(author.requests)==1
        return
    whole=next(row for row in claims if row['basis_refs'][0]['result_path']==['points'])
    leaf=next(row for row in claims if row['basis_refs'][0]['result_path']==['points',4,'y'])
    assert whole['id'] in excluded  # its actual exclusion counts include outside rows
    assert (leaf['id'] not in excluded)==allowed
    if allowed:
        exact=loop.context.workspace._publication_curve_records_within(args,identity,window,
            [['points',4,'n_observed'],['points',4,'n_excluded_immature'],['points',4,'unknown_member']])
        assert exact==[True,False,None]
    batches=[];workspace_type=type(loop.context.workspace)
    original_batch=workspace_type._publication_curve_records_within
    def counted_batch(self,arguments,identity,row_scope,paths,*,originals=None):
        batches.append(encode(paths))
        return original_batch(self,arguments,identity,row_scope,paths,originals=originals)
    with monkeypatch.context() as patch:
        patch.setattr(workspace_type,'_publication_curve_records_within',counted_batch)
        details=product_detail_paths(authorized,claims,[])[leaf['id']]
    assert batches and len(batches)==len(set(batches)), 'A coarse bound failure must not repeat the same batch within one detail qualification.'
    assert (['target','curve_observation','observed_x_range'] in details)==allowed
    assert ['target','curve_observation','method'] in details
    def unavailable(self,**kw):raise RuntimeError('Fixed static renderer unavailable; preserve actual interactive data.')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    chart_args={'chart_type':'line','result_ref':receipt['detail_ref']['path'],'x_col':'x','y_col':'actual',
        'purpose':'exploratory','title':'Original result values'}
    if allowed:
        from data_agent.agent.publication import runtime
        runtime.publication_prompt(loop)
        chart_args.update(purpose='evidence',evidence_ids=leaf['id'])
    chart_id,chart=native_tool_receipt(loop,'registry','create_chart',chart_args,result_kind='tool')
    assert chart_id and not chart.is_error
    _,charts,_,_,_,chart_rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={chart_id},_with_rows=True)
    artifact,=charts
    chart_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==chart_id)
    chart_scope=receipt_output_scope(loop.context,chart_receipt)
    hidden=disclosure_exclusions(*chart_scope,chart_rows,[],charts,[])
    assert (artifact['id'] not in hidden)==allowed
    assert artifact['target']['chart_binding']['output_scope']['row_scope'] is None
    metadata=cfg.sessions_resolved/loop.session_id/chart.data['chart_metadata_ref'];raw=metadata.read_bytes()
    if allowed:_publish_scoped_chart_fixture(loop,chart_id,'Original result values')
    for visible in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
        assert any(row['id']==artifact['id'] for row in visible)==allowed
    assert fit_calls==['power','exponential','logarithmic'] and len(author.requests)==1
    assert metadata.read_bytes()==raw
    pd.testing.assert_frame_equal(read_original_frame(loop,'dated_curve'),original)
    if case=='maturity':
        from tests.support.source_units import changed_original_data
        changed=original.copy();changed['value']=changed['value']+1
        with changed_original_data(loop,'dated_curve',changed):
            # A previous True is no authority after the actual source changes.
            stale=disclosure_exclusions(*authorized,catalogue,claims,artifacts,effects,row_checks=row_checks)
            assert leaf['id'] in stale
        assert metadata.read_bytes()==raw  # old published original is unchanged


@pytest.mark.parametrize('route',['registry','direct','automatic'])
def test_once_review_receives_current_limits_for_filtered_source_and_real_derived_alias(engine,route):
    import json
    import pandas as pd
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from tests.support.publication_runtime import native_operation_request,native_terminal_draft,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine
    times=pd.to_datetime(['2026-10-01T09:00:00+08:00','2026-10-01T11:00:00+08:00'])
    persist_original_data(loop,'orders',pd.DataFrame({'when':times,'amount':[10,20],'person':['Alice','Bob']}))
    persist_original_data(loop,'other',pd.DataFrame({'when':times,'amount':[700,800],'person':['Carol','Dave']}))
    original='Calculate the renamed amount total from orders. Inspect other privately; report only the total and its non-causal limitation.'
    note='This total describes the supplied observations and does not establish causation.'
    rename={'name':'orders','operation':'rename','rename_mapping':{'amount':'value'},'save_as':'renamed'}
    methods=['transform_data','describe_dataset']
    root=native_operation_request(loop,original,methods)
    declaration={'kind':'measurement','scope':{'datasets':['renamed'],'quantity':'sum','metrics':['value']}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=('orders','other'),operations=('transformation','inspection'))
    for source in permission['sources']:source['allow_derived']=True
    windows={'period_a':'2026-10-01T09:00:00+08:00~2026-10-01T09:00:00+08:00',
        'period_b':'2026-10-01T11:00:00+08:00~2026-10-01T11:00:00+08:00','filters':{'date_column':'when'}}
    permission['output_limits']=[{'source_ref':'orders','fields':['amount','when'],'row_scope':windows,
        'granularities':['aggregate','metadata']},
        {'source_ref':'other','fields':[],'row_scope':None,'granularities':['metadata']}]
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('real_rename','transform_data',rename)])
    changed,created=native_tool_receipt(loop,route,'transform_data',rename)
    assert changed and created['operation']=='rename' and created['rows']==2 and created['columns']==['when','value','person']
    for name,column in [('renamed','value'),('other','amount')]:
        rid,result=native_tool_receipt(loop,route,'describe_dataset',{'name':name,'sum_columns':[column]})
        assert rid
        if name=='renamed':selected_receipt=rid
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==selected_receipt)
    claims,_=read_products(loop.context.analysis_state,receipt)
    total,=[claim for claim in claims if claim['target'].get('statistic')=='sum' and claim['target'].get('metric')=='value']
    assert total['value']==30
    seen=[]
    class Review(_NativeProductModel):
        def review_live(self,view):
            disclosure=view['current_disclosure'];seen.append(deepcopy(disclosure))
            assert disclosure['session_id']==loop.session_id and disclosure['request_id']==root['source_message_ref']
            assert disclosure['output_limits']==permission['output_limits'] and disclosure['decision']=='allow'
            assert disclosure['authorization']['response_ref']==root['execution_authorization']['response_ref']
            sources={row['dataset']:row for row in disclosure['source_bindings']}
            assert {'orders','other','renamed'}<=sources.keys()
            assert sources['orders']['origins']==[{'source_ref':'orders',
                'field_origins':{'when':['when'],'amount':['amount'],'person':['person']}}]
            origin,=sources['renamed']['origins']
            assert origin['source_ref']=='orders' and origin['field_origins']['value']==['amount']
            assert sources['renamed']['identity']['parent_version_ids']==[sources['orders']['identity']['version_id']]
            assert sources['other']['origins'][0]['source_ref']=='other'
            assert all(value not in encode(disclosure) for value in ('Alice','Bob','Carol','Dave'))
            assert not any(claim.get('target',{}).get('dataset')=='other' for claim in view['claims'])
            assert 'current_disclosure' not in view.get('prior_context',{})
            return super().review_live(view)
    reviewer=Review(note,None,None,None,[],review_original=original,review_proposals=[declaration])
    reviewer.review_texts={note};loop.auxiliary_llm_client=reviewer
    body,error=runtime.publish(loop,native_terminal_draft(loop,product_refs=[('claim',total['id'])],
        content=[{'purpose':'interpretation','text':note}]))
    assert error is None and note in body and len(seen)==len(reviewer.audit_requests)==len(author.requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    answer=read_answer(loop.session_id,reference)
    assert answer['review_context']['current_disclosure']==seen[0]
    narrowed=deepcopy(seen[0]);narrowed['output_limits'][0]['fields']=[]
    assert runtime._independent_reviewed_text(answer,answer['source_snapshot'],{},
        answer['review_context']['rule_context'],state=loop.context.analysis_state,current_disclosure=narrowed)==[]
    public,_=build_view(answer,'turn')
    assert 'current_disclosure' not in encode(public) and public['body']==body
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw


@pytest.mark.parametrize('status',['absent','allow','deny','unknown','rejected','unavailable'])
def test_disclosure_review_material_keeps_no_record_empty_limits_and_nonpermission_distinct(engine,status):
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.execution_authorization import publication_output_scope,authorize_once
    from tests.support.publication_runtime import native_operation_request
    loop,_=engine
    root=native_operation_request(loop,'Explain the method and preserve actual permission status.',['preview_data'])
    output,absent=publication_output_scope(loop,with_review_context=True)
    assert output is None and absent['authorization'] is None and absent['output_limits'] is None
    assert absent['decision'] is None and absent['source_bindings']==[]
    if status=='absent':return
    permission=scope()
    if status in {'deny','unknown'}:
        permission={key:(status if key=='decision' else []) for key in permission}
    requested=[]
    class Observed(FixedAuthorizationClient):
        def chat(self,*args,**kwargs):
            from data_agent.agent.publication.contracts import ContractError
            with pytest.raises(ContractError) as unclosed:
                publication_output_scope(loop,with_review_context=True)
            assert unclosed.value.code=='execution_authorization_unclosed'
            assert root['execution_authorization']['status']=='requested'
            requested.append('requested_without_a_grant')
            if status=='unavailable':raise OSError('Original fixed transport failure')
            if status=='rejected':return Response(text='Original malformed authorization response')
            return super().chat(*args,**kwargs)
    author=Observed(permitted='all',business_scope=permission);loop.auxiliary_llm_client=author
    if status=='unavailable':
        with pytest.raises(OSError):authorize_once(loop,proposed=[ToolCall('scope_status','preview_data',{'name':'orders'})])
    else:authorize_once(loop,proposed=[ToolCall('scope_status','preview_data',{'name':'orders'})])
    if status=='unavailable':
        from data_agent.agent.publication.contracts import ContractError
        with pytest.raises(ContractError) as unclosed:
            publication_output_scope(loop,with_review_context=True)
        assert unclosed.value.code=='execution_authorization_unclosed'
        assert len(requested)==1 and root['execution_authorization']['status']=='unavailable'
        return
    output,material=publication_output_scope(loop,with_review_context=True)
    assert len(requested)==1 and material['authorization']['status']==root['execution_authorization']['status']
    assert material['decision']==(status if status in {'allow','deny','unknown'} else None)
    assert material['output_limits']==([] if status=='allow' else None)
    assert (output is not None)==(status=='allow')
    assert material['authorization']['request_ref']==root['execution_authorization']['request_ref']


def test_changed_disclosure_material_invalidates_service_cache_without_reopening_once_review(engine):
    from data_agent.agent.publication import runtime,snapshots
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_terminal_draft
    loop,_=engine
    author=authorize(loop,scope())
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','sum_columns':['amount']})
    assert rid and next(row['stats']['sum'] for row in result['field_statistics'] if row['name']=='amount')==180
    prepared=native_terminal_draft(loop)
    read=loop._publication_runtime
    service=runtime._publication_service_for(loop,prepared)
    # A cache unit stimulus, not a new permission grant: leave actual products
    # and all real C14 originals unchanged, make only the cached context stale.
    changed=deepcopy(read.review_context)
    changed['current_disclosure']['output_limits']=[{'source_ref':'orders','fields':['amount'],
        'row_scope':None,'granularities':['aggregate']}]
    service.current_disclosure=changed['current_disclosure']
    loop._publication_audit_used=True
    fresh=runtime._publication_service_for(loop,prepared)
    assert fresh is not service and fresh.snapshot.digest==service.snapshot.digest
    assert fresh.product_detail_paths==service.product_detail_paths and fresh.current_disclosure!=service.current_disclosure
    assert fresh.auditor is None and loop._publication_audit_used and len(author.requests)==1
    loop._publication_runtime=read._replace(review_context=changed)
    with pytest.raises(ContractError) as refused:
        snapshots._verify_publication_state(loop,read.snapshot.as_dict(),loop._publication_runtime)
    assert refused.value.code=='publication_disclosure'
    loop._publication_runtime=read
    snapshots._verify_publication_state(loop,read.snapshot.as_dict(),read)


@pytest.mark.parametrize('fault',['bytes','missing'])
def test_bad_current_c14_original_stops_before_semantic_review_with_same_products(engine,fault):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_terminal_draft
    loop,cfg=engine
    author=authorize(loop,scope())
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','sum_columns':['amount']})
    assert rid and next(row['stats']['sum'] for row in result['field_statistics'] if row['name']=='amount')==180
    prepared=native_terminal_draft(loop)
    service=runtime._publication_service_for(loop,prepared)
    material=loop._publication_runtime.review_context['current_disclosure']
    path=cfg.sessions_resolved/loop.session_id/material['authorization']['response_ref']['path']
    original=path.read_bytes()
    try:
        if fault=='bytes':path.write_bytes(original+b' ')
        else:path.unlink()
        with pytest.raises((ContractError,OSError)):
            runtime._publication_service_for(loop,prepared)
        assert not getattr(loop,'_publication_audit_used',False) and len(author.requests)==1
        assert loop._publication_service is service and not loop.context.analysis_state.accepted_answers
    finally:path.write_bytes(original)
    assert runtime._publication_service_for(loop,prepared) is service


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('partial',[False,True])
def test_fresh_daily_leaf_is_qualified_without_publishing_its_excluded_parent_or_neighbors(engine,monkeypatch,route,partial):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import build_reference_catalog,expand_reference_tables
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,source_page
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    # Keep generated report timestamps distinct from the private business-value oracle.
    from datetime import datetime
    from data_agent.tools import report as report_owner
    class ReportClock(datetime):
        @classmethod
        def now(cls, tz=None):return cls(2026,11,25,11,11,tzinfo=tz)
    monkeypatch.setattr(report_owner,'datetime',ReportClock)
    loop,cfg=engine
    first='2026-10-01T09:00:00+08:00';later='2026-10-02T09:00:00+08:00'
    persist_original_data(loop,'a',pd.DataFrame({'when':[first,later]+(['bad'] if partial else []),
        'revenue':[10,20]+([999] if partial else [])}))
    persist_original_data(loop,'b',pd.DataFrame({'when':[first,later],'orders':[100,200]}))
    args={'datasets':'a,b','date_col':'when','metrics':'a:revenue,b:orders'}
    original='Calculate the complete aligned result privately. Publish the first a daily aggregate, its arithmetic negation, and the finite daily-method limitation only.'
    root=native_operation_request(loop,original,['synthesize_time_series'])
    declaration={'kind':'measurement','scope':{'datasets':['a'],'quantity':'value','metrics':['revenue']}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=('a','b'),operations=('transformation',))
    permission['output_limits']=[{'source_ref':'a','fields':['revenue'],
        'row_scope':{'start_date':first,'end_date':first,'filters':{'date_column':'when'}},'granularities':['aggregate']},
        {'source_ref':'b','fields':[],'row_scope':None,'granularities':['aggregate']}]
    author=authorize_existing_request(loop,permitted=['synthesize_time_series'],business_scope=permission,
        proposed=[ToolCall('private_complete_alignment','synthesize_time_series',args)])
    rid,result=native_tool_receipt(loop,route,'synthesize_time_series',args)
    assert rid and [(row['a'],row['b']) for row in result['aligned_data']]==[(10,100),(20,200)]
    assert result['observation']['a']['excluded_rows']==(1 if partial else 0)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    parent,=[claim for claim in claims if claim['basis_refs'][0]['result_path']==['aligned_data']]
    private=build_reference_catalog([parent])
    operand=lambda path:next(key for key,row in private.items() if row.get('path')==path and row['kind']=='quantity')
    legal,late,other=operand([0,'a']),operand([1,'a']),operand([0,'b'])
    if route!='registry' and partial:
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,quantity_reference_ids
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        quantities=quantity_reference_ids(output_scope,claims,rows)
        assert legal in quantities and late not in quantities and other not in quantities
        assert parent['id'] in disclosure_exclusions(*output_scope,rows,claims,[],[])
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    read=loop._publication_runtime
    assert legal in read.quantity_refs and late not in read.quantity_refs and other not in read.quantity_refs
    assert parent['id'] in next(req for req in read.snapshot.as_dict()['requirements'] if req['id']==root['id'])['disclosure_excluded_refs']
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    assert not any(row['ref']==parent['id'] for row in model_product_slots(view).values())
    offered=expand_reference_tables(view)
    slots=[slot for slot,row in offered.items() if row.get('claim_id')==parent['id'] and row.get('path')==[0,'a']]
    assert len(slots)==1 and all(row.get('path')==[0,'a'] for row in offered.values() if row.get('claim_id')==parent['id'])
    slot=slots[0]
    text='First permitted daily aggregate: 10; arithmetic negation: -10. Finite contributing observations do not prove complete-period coverage.'
    class Review(_NativeProductModel):
        def review_live(self,request):
            assert request['current_disclosure']['output_limits']==permission['output_limits']
            part,=[row for row in request['parts'].values() if row.get('kind')=='text']
            assert part['text']==text
            return super().review_live(request)
    reviewer=Review(text,None,None,None,[],review_original=original,review_proposals=[declaration])
    reviewer.review_texts={text};loop.auxiliary_llm_client=reviewer
    content={'purpose':'interpretation','runs':[{'text':'First permitted daily aggregate: '},{'ref':slot},
        {'text':'; arithmetic negation: '},{'expression':{'op':'negate','inputs':[{'ref':slot}]},'display':{'style':'raw','decimals':0}},
        {'text':'. Finite contributing observations do not prove complete-period coverage.'}]}
    response=Response(tool_calls=[ToolCall('selected_leaf_only','submit_answer',{'products':[],'content':[content]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and text in body and len(author.requests)==len(reviewer.audit_requests)==1
    assert not any(row['kind']=='claim' and row.get('ref')==parent['id'] and row['disposition']=='accepted' for row in loop._accepted_answer['render_trace'])
    answer=loop._accepted_answer
    assert next(claim for claim in answer['source_snapshot']['claims'] if claim['id']==parent['id'])['value']==result['aligned_data']
    public,catalog=build_view(answer,'turn')
    assert not any(claim['id']==parent['id'] for claim in public['claims'])
    assert public['method_detail_status']=='partial'  # value/expression allowed; necessary date metadata is withheld
    assert legal in catalog and late not in catalog and other not in catalog
    if route!='registry':
        return  # Registry covers every original disclosure/method branch and its repeated cold/export consumers.
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    pages=[];offset=0
    while True:
        page=source_page(loop.context,reference['path'],expected_sha256=reference['sha256'],source_answer=reference['answer_id'],
            scope='turn',offset=offset,max_chars=2000,limit=None)
        pages.append(page)
        if page['next_offset'] is None:break
        offset=page['next_offset']
    assert json.loads(''.join(page['content'] for page in pages))==public
    assert all(page['view_sha256']==digest(encode(public)) for page in pages)
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        if fmt=='html':
            assert '<body>' in content and '</body>' in content
            content=content.split('<body>',1)[1].split('</body>',1)[0]
        assert has_numeric_literal(content,10,html=(fmt=='html')) and not any(has_numeric_literal(content,value,html=(fmt=='html')) for value in (20,100,200))
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw and digest(raw.decode('utf-8'))==reference['sha256']


@pytest.mark.parametrize('route,disclosure',[('registry','first_day'),('direct','two_days'),('automatic','value_only'),
    ('registry','two_days_reject_second')])
def test_daily_leaf_method_uses_its_own_contributors_not_global_or_neighbor_samples(engine,route,disclosure):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import expand_reference_tables,quantity_members
    from data_agent.agent.publication.answer_source import build_view,source_page,accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.workbench_view import _basis_text,build_workbench_view,workbench_answer_scope
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop,cfg=engine
    times=['2026-10-01T09:00:00+08:00','2026-10-01T10:00:00+08:00',
        '2026-10-02T11:00:00+08:00','2026-10-02T12:00:00+08:00','2026-10-02T13:00:00+08:00']
    persist_original_data(loop,'a',pd.DataFrame({'when':times+['bad'],'revenue':[4,6,5,7,8,999],
        'note':['Alice_private_sample']*6}))
    persist_original_data(loop,'b',pd.DataFrame({'when':[times[0],times[2]],'orders':[100,200]}))
    original='Compute the original complete daily alignment privately; publish the permitted a daily values with their own actual method and sample details.'
    root=native_operation_request(loop,original,['synthesize_time_series'])
    declaration={'kind':'measurement','scope':{'datasets':['a'],'quantity':'value','metrics':['revenue']}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=('a','b'),operations=('transformation',))
    windows={'period_a':times[0]+'~'+times[1],'filters':{'date_column':'when'}}
    if disclosure.startswith('two_days'):windows['period_b']=times[2]+'~'+times[4]
    permission['output_limits']=[{'source_ref':'a','fields':['revenue'] if disclosure=='value_only' else ['when','revenue'],
        'row_scope':windows,'granularities':['metadata','aggregate']},
        {'source_ref':'b','fields':[],'row_scope':None,'granularities':['metadata','aggregate']}]
    args={'datasets':'a,b','date_col':'when','metrics':'a:revenue,b:orders'}
    author=authorize_existing_request(loop,permitted=['synthesize_time_series'],business_scope=permission,
        proposed=[ToolCall('real_daily_contributors','synthesize_time_series',args)])
    rid,result=native_tool_receipt(loop,route,'synthesize_time_series',args)
    assert rid and [(row['a'],row['b']) for row in result['aligned_data']]==[(10,100),(20,200)]
    assert result['observation']['a']['rows']==6 and result['observation']['a']['effective_rows']==5
    assert [row['a']['effective_rows'] for row in result['aligned_contributions']]==[2,3]
    assert result['aligned_contributions'][0]['a']['time_range']=={'start':times[0],'end':times[1]}
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    parent,=[row for row in claims if row['basis_refs'][0]['result_path']==['aligned_data']]
    assert all('synthesis_contributions' not in row['target'] for row in claims if row['id']!=parent['id'])
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json);offered=expand_reference_tables(view)
    from copy import deepcopy
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError
    original_host=loop._publication_runtime.snapshot.as_dict();mechanical=deepcopy(original_host)
    assert freeze_host_snapshot(**mechanical).digest==loop._publication_runtime.snapshot.digest
    if route=='registry':
        for fault in ('missing','count','field','day','time','owner','total','extra'):
            broken=deepcopy(mechanical);target=next(row['target'] for row in broken['claims'] if row['id']==parent['id'])
            if fault=='missing':target.pop('synthesis_contributions')
            elif fault=='owner':target['synthesis_contributions'][0]['unbound_source']=deepcopy(target['synthesis_contributions'][0]['a'])
            elif fault=='extra':target['synthesis_contributions'][0]['a']['unbound_note']='Alice'
            else:
                detail=target['synthesis_contributions'][0]['a']
                if fault=='count':detail['effective_rows']=True
                elif fault=='field':detail['metric_column']='orders'
                elif fault=='day':detail['day']=target['synthesis_contributions'][1]['a']['day']
                elif fault=='time':detail['time_range']['start']='not_an_instant'
                else:detail['effective_rows']+=1
            with pytest.raises(ContractError) as refused:freeze_host_snapshot(**broken)
            assert refused.value.code in {'synthesis_contributions','invalid_fields'}
    assert loop._publication_runtime.snapshot.as_dict()==original_host
    assert not any(row['ref']==parent['id'] for row in model_product_slots(view).values())
    indices=[0,1] if disclosure.startswith('two_days') else [0]
    contents=[];texts=[]
    for index in indices:
        slot,= [slot for slot,row in offered.items() if row.get('claim_id')==parent['id'] and row.get('path')==[index,'a']]
        prefix='First daily total: ' if index==0 else 'Second daily total: '
        contents.append({'purpose':'interpretation','runs':[{'text':prefix},{'ref':slot,'display':{'style':'raw','decimals':0}},{'text':'.'}]})
        texts.append(prefix+str(10 if index==0 else 20)+'.')
    class Review(_NativeProductModel):
        def review_live(self,request):
            assert request['current_disclosure']['output_limits']==permission['output_limits']
            for index in indices:
                label=times[0] if index==0 else times[2]
                if disclosure!='value_only':assert label in request['rendered_candidate']
            response=super().review_live(request)
            if disclosure=='two_days_reject_second':
                decisions=json.loads(response.text)
                for pid,item in request['parts'].items():
                    if item['kind']=='text' and item.get('text','').startswith('Second daily total:'):
                        decisions['decisions'][pid]={'disposition':'gap','reason':'Refuse this original optional wording.'}
                return Response(text=encode(decisions))
            return response
    reviewer=Review(original,None,None,None,[],review_original=original,review_proposals=[declaration])
    reviewer.review_texts=set(texts);loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('daily_leaf_method','submit_answer',{'products':[],'content':contents})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and texts[0] in body
    if disclosure=='two_days_reject_second':
        assert texts[1] not in body and times[2] not in body and not has_numeric_literal(body,20)
        indices=[0]
    else:assert all(text in body for text in texts)
    if disclosure=='two_days':
        # Same-scope recovery via the real fallback owner; not a commit-fault run.
        from data_agent.agent.publication.contracts import SCHEMA
        previous=deepcopy(loop._accepted_answer)
        old_contexts=[row for row in previous['render_trace'] if row.get('scope_bindings')]
        # Component stimulus: only one typed member remains reusable. The
        # shared original block must not rebind the omitted day to this text.
        from data_agent.agent.publication.answer_references import build_reference_catalog
        dropped={key for key,row in build_reference_catalog([parent]).items()
            if row['kind']=='quantity' and row['path']==[1,'a']}
        read=loop._publication_runtime
        kept,=runtime._independent_reviewed_text(previous,previous['source_snapshot'],{},
            previous['review_context']['rule_context'],state=loop.context.analysis_state,
            execution_texts=read.execution_texts,current_disclosure=read.review_context.get('current_disclosure'),
            quantity_refs=tuple(key for key in read.quantity_refs if key not in dropped),product_detail_paths=read.product_detail_paths)
        assert kept['text']==texts[0] and len(kept['method_contexts'])==2
        for context in kept['method_contexts']:
            assert all(row['path']==[0,'a'] and row['part_id']==kept['part_id'] for row in context['scope_bindings'])
            assert all(path[:2]!=['target','synthesis_contributions'] or path[2:4]==[0,'a'] for path in context['product_detail_paths'])
        retained=runtime._publish_fallback(loop,loop._publication_runtime.snapshot,
            {'code':'repair_capacity_refusal','reason':'Component recovery of two exact day values with shared method.'},
            {'schema':SCHEMA,'sections':[],'issues':[]},retain_from=previous,require_product=True)
        body=retained['body'];new_contexts=[row for row in retained['render_trace'] if row.get('scope_bindings')]
        assert [span_text(retained,row) for row in new_contexts]==[span_text(previous,row) for row in old_contexts]
        shared,=[row for row in new_contexts if row['part_id'].endswith(':common')]
        assert len(shared['scope_bindings'])==2 and len({row['part_id'] for row in shared['scope_bindings']})==2
        assert body.count(span_text(retained,shared))==1 and all(text in body for text in texts)
    assert len(author.requests)==len(reviewer.audit_requests)==1
    assert 'Alice_private_sample' not in body and not any(has_numeric_literal(body,n) for n in (100,200,999))
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference);public,_=build_view(answer,'turn')
    contexts=[row for row in answer['render_trace'] if row.get('scope_bindings')]
    common,=[row for row in contexts if row['part_id'].endswith(':common')]
    specific=[row for row in contexts if row is not common]
    assert len(contexts)==len(indices)+1 and not public['claims']
    assert {tuple(row['path']) for row in common['scope_bindings']}=={(index,'a') for index in indices}
    assert not any(path[:2]==['target','synthesis_contributions'] for path in common['product_detail_paths'])
    assert body.count(span_text(answer,common))==1
    for index in indices:
        context,=[row for row in specific if row['scope_bindings'][0]['path']==[index,'a']]
        member={'kind':'quantity','claim_id':parent['id'],'path':[index,'a']}
        actual=accepted_product_detail_paths(answer,'claim',parent['id'],members=[member])
        base=['target','synthesis_contributions',index,'a']
        assert ([*base,'effective_rows'] in actual)==(disclosure!='value_only')
        assert all(path[:2]!=['target','synthesis_contributions'] or path[2:4]==[index,'a'] for path in actual)
        if disclosure!='value_only':
            assert has_numeric_literal(span_text(answer,context),2 if index==0 else 3)
            assert times[0 if index==0 else 2] in span_text(answer,context)
        else:assert '详情尚未完整交付' in span_text(answer,context) and not any(time in span_text(answer,context) for time in times)
        value_part,=[row for row in answer['render_trace'] if row['part_id']==context['scope_bindings'][0]['part_id']]
        assert member in quantity_members(value_part['host_bindings'])
        assert span_text(answer,context) in _basis_text(answer,[value_part],parent['id'])
        assert span_text(answer,common) in _basis_text(answer,[value_part],parent['id'])
        for other_context in specific:
            if other_context is not context:assert span_text(answer,other_context) not in _basis_text(answer,[value_part],parent['id'])
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    scope_view=workbench_answer_scope(answer,{})
    assert not scope_view['claims'] and len(scope_view['references'])==len(indices)
    workbenches=[build_workbench_view(loop.context.analysis_state),
        Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))]
    for workbench in workbenches:
        rows=[row for row in workbench['verified_conclusions'] if row.get('confidence')=='reference_bound']
        assert len(rows)==len(indices) and not workbench['reviewed_guidance']
        assert all(span_text(answer,common) in row['summary'] for row in rows)
        for context in specific:
            row,=[row for row in rows if span_text(answer,context) in row['summary']]
            assert all(span_text(answer,other) not in row['summary'] for other in specific if other is not context)
        assert all(row['id']!=parent['id'] for row in rows)
    pages=[];offset=0
    while True:
        page=source_page(loop.context,reference['path'],expected_sha256=reference['sha256'],source_answer=reference['answer_id'],
            scope='turn',offset=offset,max_chars=2000,limit=None)
        pages.append(page)
        if page['next_offset'] is None:break
        offset=page['next_offset']
    assert json.loads(''.join(page['content'] for page in pages))==public
    assert all(page['view_sha256']==digest(encode(public)) for page in pages)
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        if fmt=='markdown':assert all(span_text(answer,context) in content for context in contexts)
        elif disclosure!='value_only':assert '有效贡献行数' in content
        assert 'Alice_private_sample' not in content and not any(has_numeric_literal(content,n,html=(fmt=='html')) for n in (100,200,999))
    assert path.read_bytes()==raw


@pytest.mark.parametrize('route,disclosure,selection,retain',[
    ('registry','y_only','quantity',False),('direct','point_details','quantity',False),
    ('automatic','diagnostics_outside','quantity',False),('registry','point_details','coordinate',False),
    ('direct','point_details','both',True)])
def test_curve_leaf_method_keeps_point_sample_separate_from_curve_and_private_diagnostics(engine,monkeypatch,route,disclosure,selection,retain):
    from copy import deepcopy
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths,source_page
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode,digest,SCHEMA
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine;weight='PRIVATE_WEIGHT_Alice';maturity='PRIVATE_MATURITY_Alice'
    rows=[]
    for age,value in enumerate([.8,.64,.48,.32,.24,.2,.16],1):
        when=f'2026-10-{age:02d}'
        rows += [{'when':when,'age':age,'retention':value,weight:100,maturity:7},
                 {'when':when,'age':age,'retention':value/2,weight:300,maturity:7}]
        diagnostic_date='2026-09-01' if disclosure=='diagnostics_outside' else when
        rows += [{'when':diagnostic_date,'age':age,'retention':value2,weight:900,maturity:through}
                 for value2,through in [(0,7),(None,7),(99,0)]]
    persist_original_data(loop,'orders',pd.DataFrame(rows))
    args={'name':'orders','x_col':'age','y_col':'retention','weight_col':weight,'mature_through_col':maturity,'zero_values':'exclude'}
    original='Compute the original weighted mature curve privately; publish its final y value with the actual point method and only permitted sample details. Keep the complete point table private.'
    root=native_operation_request(loop,original,['curve_fitting'])
    declaration={'kind':'series','scope':{'datasets':['orders'],'metrics':['retention'],
        'parameters':{'zero_values':'exclude','curve_weight_col':weight,'curve_mature_through_col':maturity}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('description',))
    permission['output_limits']=[{'source_ref':'orders','fields':['retention'] if disclosure=='y_only' else ['age','retention',weight,maturity],
        'row_scope':{'start_date':'2026-10-07','end_date':'2026-10-07','filters':{'date_column':'when'}},'granularities':['metadata','aggregate']}]
    fits=[];fit=curve_owner._fit
    def original_fit(x,y,family):fits.append(family);return fit(x,y,family)
    monkeypatch.setattr(curve_owner,'_fit',original_fit)
    author=authorize_existing_request(loop,permitted=['curve_fitting'],business_scope=permission,
        proposed=[ToolCall('point_original','curve_fitting',args)])
    rid,result=native_tool_receipt(loop,route,'curve_fitting',args)
    assert rid and len(fits)==3 and result['effective_n']==7
    point=result['points'][6]
    assert point['y']==pytest.approx(.1) and point['n_observed']==2 and point['weight_sum']==400
    assert [point[key] for key in ('n_excluded_zeros','n_excluded_invalid','n_excluded_immature')]==[1,1,1]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    parent,=[row for row in claims if row['basis_refs'][0]['result_path']==['points']]
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json);offered=expand_reference_tables(view)
    slot,=[slot for slot,row in offered.items() if row.get('claim_id')==parent['id'] and row.get('path')==[6,'y'] and row['kind']=='quantity']
    coordinate=next((slot for slot,row in offered.items() if row.get('claim_id')==parent['id'] and row.get('path')==[6,'y'] and row['kind']=='coordinate'),None)
    assert not any(row['ref']==parent['id'] for row in model_product_slots(view).values())
    text=('Permitted final curve coordinate: 7.' if selection=='coordinate' else
        'Permitted final curve value: 0.1 at coordinate 7.' if selection=='both' else 'Permitted final curve value: 0.1.')
    class Review(_NativeProductModel):
        def review_live(self,request):
            assert request['current_disclosure']['output_limits']==permission['output_limits']
            # The independently required final-y scalar is also legitimately rendered.
            assert '| 该点实际纳入观测数 | 2 |' in request['rendered_candidate']
            assert '按显式人数列加权' in request['rendered_candidate'] and '按显式最大已观测日龄逐点筛选' in request['rendered_candidate']
            response=super().review_live(request)
            if retain:
                document=json.loads(response.text)
                for key,part in request['parts'].items():
                    if part['kind']=='text':document['decisions'][key]['segment_sources_only']=True
                return Response(text=encode(document))
            return response
    reviewer=Review(text,None,None,None,[],review_original=original,review_proposals=[declaration]);reviewer.review_texts={text}
    loop.auxiliary_llm_client=reviewer
    runs=([{'text':'Permitted final curve coordinate: '},{'ref':coordinate,'display':{'style':'raw','decimals':0}},{'text':'.'}]
        if selection=='coordinate' else [{'text':'Permitted final curve value: '},{'ref':slot,'display':{'style':'raw','decimals':1}}]
        +([{'text':' at coordinate '},{'ref':coordinate,'display':{'style':'raw','decimals':0}}] if selection=='both' else [])+[{'text':'.'}])
    if selection!='quantity':assert coordinate is not None
    required_point_ids={claim['id'] for claim in claims if claim['basis_refs'][0]['result_path']==['points',6,'y']}
    selected=[key for key,row in model_product_slots(view).items()
              if row['kind']=='claim' and row['ref'] in required_point_ids] if selection=='coordinate' else []
    response=Response(tool_calls=[ToolCall('curve_point_method','submit_answer',{'products':selected,'content':[{'purpose':'interpretation','runs':runs}]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and text in body and len(author.requests)==len(reviewer.audit_requests)==1 and len(fits)==3
    assert '| 纳入坐标点数 |' not in body and '| 该点实际纳入观测数 | 2 |' in body
    assert ('| 该点排除零值数 | 1 |' in body)==(disclosure!='diagnostics_outside')
    assert ('| 该点实际权重合计 | 400.0 |' in body)==(disclosure!='y_only')
    if disclosure=='y_only':assert weight not in body and maturity not in body and '该点实际x坐标' not in body
    if retain:
        candidate=deepcopy(loop._accepted_answer)
        old=[span_text(candidate,row) for row in candidate['render_trace'] if row.get('scope_bindings')]
        retained=runtime._publish_fallback(loop,loop._publication_runtime.snapshot,
            {'code':'repair_capacity_refusal','reason':'Component recovery of exact quantity and coordinate methods.'},
            {'schema':SCHEMA,'sections':[],'issues':[]},retain_from=candidate,require_product=True)
        body=retained['body']
        assert [span_text(retained,row) for row in retained['render_trace'] if row.get('scope_bindings')]==old
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference);contexts=[row for row in answer['render_trace'] if row.get('scope_bindings')]
    assert len(contexts)==(3 if selection=='both' else 2) and len({row['part_id'] for row in contexts})==len(contexts)
    common,=[row for row in contexts if row['part_id'].endswith(':common')]
    assert len(common['scope_bindings'])==(2 if selection=='both' else 1) and body.count(span_text(answer,common))==1
    for context in contexts:
        for binding in context['scope_bindings']:
            assert binding['path']==[6,'y']
            if binding['kind']=='coordinate':
                assert '该点实际纳入观测数' not in span_text(answer,context) and '400' not in span_text(answer,context)
            if retain:assert binding['part_id'].startswith('retained:')
    kind='coordinate' if selection=='coordinate' else 'quantity'
    actual=accepted_product_detail_paths(answer,'claim',parent['id'],members=[{'kind':kind,'claim_id':parent['id'],'path':[6,'y']}])
    assert (['value',6,'n_observed'] in actual)==(selection!='coordinate')
    assert ['target','curve_observation','effective_n'] not in actual
    assert (['value',6,'n_excluded_zeros'] in actual)==(disclosure!='diagnostics_outside' and selection!='coordinate')
    assert (['value',6,'weight_sum'] in actual)==(disclosure!='y_only' and selection!='coordinate')
    assert not any(path[:1]==['value'] and path[1]!=6 for path in actual)
    public,_=build_view(answer,'turn')
    scalar_ids={row['id'] for row in claims if row['basis_refs'][0]['result_path']==['points',6,'y']}
    assert all(row['id'] in scalar_ids and row['value']==pytest.approx(.1) for row in public['claims'])
    assert not any(row['id']==parent['id'] for row in public['claims'])
    assert public['method_detail_status']==('complete' if disclosure=='point_details' else 'partial')
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    for workbench in [build_workbench_view(loop.context.analysis_state),Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))]:
        visible=[row for row in workbench['verified_conclusions'] if row.get('confidence')=='reference_bound']
        assert len(visible)==1 and all(span_text(answer,context) in visible[0]['summary'] for context in contexts) and not workbench['reviewed_guidance']
        if disclosure=='y_only':assert weight not in encode(workbench) and maturity not in encode(workbench)
    pages=[];offset=0
    while True:
        page=source_page(loop.context,reference['path'],expected_sha256=reference['sha256'],source_answer=reference['answer_id'],
            scope='turn',offset=offset,max_chars=2000,limit=None);pages.append(page)
        if page['next_offset'] is None:break
        offset=page['next_offset']
    assert json.loads(''.join(page['content'] for page in pages))==public
    assert all(page['view_sha256']==digest(encode(public)) for page in pages)
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert '该点实际纳入观测数' in content and '按显式人数列加权' in content
        if disclosure=='y_only':assert weight not in content and maturity not in content
    assert path.read_bytes()==raw and len(fits)==3


@pytest.mark.parametrize('date_fields',[[],['day'],['day','PRIVATE_DATE_Alice']])
def test_describe_actual_method_members_follow_the_shared_scalar_body_component(engine,date_fields):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    from data_agent.agent.execution_authorization import receipt_output_scope
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.rendered_text import has_numeric_literal
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10,20],
        'day':pd.to_datetime(['2020-07-01','2020-07-03']),
        'PRIVATE_DATE_Alice':pd.to_datetime(['2030-01-01','2030-01-09'])}))
    root=native_operation_request(loop,'Compute the original row count and amount total, with permitted typed date observations.',['describe_dataset'])
    permission=scope();permission['output_limits']=[{'source_ref':'orders','fields':['amount',*date_fields],
        'row_scope':None,'granularities':['aggregate','metadata']}]
    arguments={'name':'orders','record_count':True,'sum_columns':['amount']}
    author=authorize_existing_request(loop,permitted=['describe_dataset'],business_scope=permission,
        proposed=[ToolCall('two_real_scalars','describe_dataset',arguments)])
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',arguments)
    assert rid and result['shape']['rows']==2 and result['field_statistics'][0]['stats']['sum']==30
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    products=[next(row for row in claims if row['target'].get('statistic')==statistic) for statistic in ('rows','sum')]
    paths=product_detail_paths(receipt_output_scope(loop.context,receipt),products,[])
    renderer=Renderer(product_detail_paths=paths);renderer.bind_products(products)
    for product in products:renderer.add_claim(product,part_id=product['id'],ref=product['id'],requirement_ids=[root['id']])
    body=renderer.body
    assert has_numeric_literal(body,2) and has_numeric_literal(body,30)
    actual=[row for row in renderer.trace if row['kind']=='claim']
    assert len(actual)==2 and len({(row['start'],row['end']) for row in actual})==1
    expected=[['target','observed_date_columns','columns',name] for name in date_fields]
    for product in products:assert sorted(renderer.displayed_detail_paths(product))==sorted(expected)
    for name,stamp in [('day','2020-07-01'),('PRIVATE_DATE_Alice','2030-01-01')]:assert (stamp in body)==(name in date_fields)
    assert len(author.requests)==1


@pytest.mark.parametrize('partial,disclosure,retain,accept_heading,accept_value',[
    (False,'future_only',False,True,True),(True,'future_only',False,True,True),
    (False,'history_and_selected',False,True,True),(True,'history_and_selected',False,True,True),
    (False,'history_and_selected',True,True,True),(False,'future_only',True,False,True),
    (False,'history_and_selected',False,True,False)])
def test_forecast_single_future_operand_uses_its_actual_timestamp_without_refitting(engine,monkeypatch,partial,disclosure,retain,accept_heading,accept_value):
    import json
    import numpy as np
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import build_reference_catalog,expand_reference_tables
    from data_agent.agent.publication.answer_source import build_view,source_page,accepted_product_detail_paths,method_context_members
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode,digest,SCHEMA,ContractError
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.workbench_view import _basis_text,build_workbench_view
    from data_agent.agent.analysis_state import load_analysis_state
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine
    dates=[date.isoformat() for date in pd.date_range('2026-09-01',periods=30)]
    persist_original_data(loop,'orders',pd.DataFrame({'day':dates+(['bad'] if partial else []),
        'amount':list(range(1,31))+([999] if partial else [])}))
    original='Compute the original auto forecast; publish only the second future point and retain the uncalibrated prediction limitation.'
    root=native_operation_request(loop,original,['forecast'])
    declaration={'kind':'forecast','scope':{'datasets':['orders'],'metrics':['amount'],
        'parameters':{'forecast_periods':3,'forecast_date_col':'day','forecast_method':'auto','forecast_output':'forecast'}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('modeling',))
    window=({'period_a':'2026-09-01~2026-09-30','period_b':'2026-10-02~2026-10-02','filters':{'date_column':'day'}}
        if disclosure=='history_and_selected' else
        {'start_date':'2026-10-02','end_date':'2026-10-02','filters':{'date_column':'day'}})
    permission['output_limits']=[{'source_ref':'orders','fields':['day','amount'] if disclosure=='history_and_selected' else ['amount'],
        'row_scope':window,'granularities':['aggregate','metadata']}]
    args={'name':'orders','target_col':'amount','date_col':'day','periods':3,'method':'auto'}
    author=authorize_existing_request(loop,permitted=['forecast'],business_scope=permission,
        proposed=[ToolCall('complete_private_forecast','forecast',args)])
    calls=[];fit=np.polyfit
    def observed(*args,**kwargs):calls.append(1);return fit(*args,**kwargs)
    monkeypatch.setattr(np,'polyfit',observed)
    rid,result=native_tool_receipt(loop,'registry','forecast',args)
    assert rid and [row['yhat'] for row in result['forecast']]==pytest.approx([31,32,33]) and len(calls)==2
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    parent,=[claim for claim in claims if claim['basis_refs'][0]['result_path']==['forecast']]
    catalog=build_reference_catalog([parent])
    keys={row['path'][0]:key for key,row in catalog.items() if row['kind']=='quantity' and row['path'][-1]=='yhat'}
    runtime.publication_prompt(loop)
    assert keys[1] in loop._publication_runtime.quantity_refs and keys[0] not in loop._publication_runtime.quantity_refs and keys[2] not in loop._publication_runtime.quantity_refs
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    assert not any(row['ref']==parent['id'] for row in model_product_slots(view).values())
    slot,=[slot for slot,row in expand_reference_tables(view).items() if row.get('claim_id')==parent['id'] and row.get('path')==[1,'yhat']]
    heading,=[row for row in expand_presentation_slots(view) if row['owner']=={'kind':'claim','ref':parent['id']}
        and row['path']==['target','forecast_method','reference_heading']]
    heading_text='Recorded method for this exact future value'
    text='Second future point: 32. The original prediction band remains uncalibrated; this is not an observed value.'
    class Review(_NativeProductModel):
        def review_live(self,request):
            assert heading_text in request['rendered_candidate'] and request['current_disclosure']['output_limits']==permission['output_limits']
            response=super().review_live(request);returned=json.loads(response.text)
            for key,part in request['parts'].items():
                if part['kind']=='text':
                    returned['decisions'][key].update(disposition='accept' if accept_value else 'gap',
                        reason='Explicit original fixture permits this value.' if accept_value else 'Original value wording is refused.')
                    if accept_value:returned['decisions'][key]['segment_sources_only']=True
                if part.get('purpose')=='product_presentation' and not accept_heading:
                    returned['decisions'][key]={'disposition':'gap','reason':'Refuse this optional method heading.'}
            return Response(text=encode(returned))
    reviewer=Review(text,None,None,None,[],review_original=original,review_proposals=[declaration])
    reviewer.review_texts={text}
    reviewer.review_presentations={encode({key:heading[key] for key in ('owner','path','role')}|{'text':heading_text})}
    loop.auxiliary_llm_client=reviewer
    content={'purpose':'interpretation','runs':[{'text':'Second future point: '},{'ref':slot,'decimals':0},
        {'text':'. The original prediction band remains uncalibrated; this is not an observed value.'}]}
    response=Response(tool_calls=[ToolCall('only_actual_future_member','submit_answer',{'products':[],'content':[content],
        'presentation':[{'slot':heading['slot'],'text':heading_text}]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and (text in body)==accept_value and len(calls)==2 and len(author.requests)==len(reviewer.audit_requests)==1
    if retain:
        original_candidate=deepcopy(loop._accepted_answer)
        old_contexts=[row for row in original_candidate['render_trace'] if row.get('scope_bindings')]
        retained=runtime._publish_fallback(loop,loop._publication_runtime.snapshot,
            {'code':'repair_capacity_refusal','reason':'Explicit component recovery stimulus; retain independent original members.'},
            {'schema':SCHEMA,'sections':[],'issues':[]},retain_from=original_candidate,require_product=True)
        body=retained['body']
        new_contexts=[row for row in retained['render_trace'] if row.get('scope_bindings')]
        assert [span_text(retained,row) for row in new_contexts]==[span_text(original_candidate,row) for row in old_contexts]
        assert all(binding['part_id'].startswith('retained:') for row in new_contexts for binding in row['scope_bindings'])
        assert not runtime._published_product_refs(retained)['claim'] and runtime._published_quantities(retained)
    assert runtime.commit(loop,{'role':'assistant'},body) is None and len(calls)==2
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    answer=read_answer(loop.session_id,reference)
    if not accept_value:
        assert not any(row.get('scope_bindings') for row in answer['render_trace'])
        assert accepted_product_detail_paths(answer,'claim',parent['id'])==[]
        assert not build_view(answer,'turn')[1] and len(calls)==2
        return
    contexts=[row for row in answer['render_trace'] if row.get('scope_bindings')];assert len(contexts)==2
    common,=[row for row in contexts if row['part_id'].endswith(':common')]
    context,=[row for row in contexts if row is not common]
    members=[{'kind':'quantity','claim_id':parent['id'],'path':[1,'yhat']}]
    for row in contexts:
        assert method_context_members(answer,row)==members and row['kind']=='limitation' and row['scope_claims']==[parent['id']]
    assert (heading_text in body)==accept_heading
    assert '请求未来期数' in span_text(answer,common) and '请求未来期数' not in span_text(answer,context)
    paths=accepted_product_detail_paths(answer,'claim',parent['id'],members=members)
    assert paths==common['product_detail_paths']+context['product_detail_paths'] and ['value',0,'date'] not in paths and ['value',2,'date'] not in paths
    allowed=disclosure=='history_and_selected'
    assert (['value',1,'date'] in paths)==allowed
    assert (['target','forecast_method','backtest_split','training_points'] in paths)==allowed
    if allowed:
        assert '2026-10-02T00:00:00' in span_text(answer,context) and '| 回测拟合训练点数 | 27 |' in body and '| 留出验证点数 | 3 |' in body
    else:assert '日期定位未获本轮披露资格' in body and '回测拟合训练点数' not in body
    assert '未来不确定性已验证' in body and 'false' in body.lower()
    public,_=build_view(answer,'turn')
    assert public['body']==body and not public['claims']
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    if not partial and disclosure=='future_only' and not retain:
        for fault in ('member','kind','owner','part','span','path','missing'):
            broken=deepcopy(answer)
            invalid=next(row for row in broken['render_trace'] if row.get('scope_bindings'))
            if fault=='member':invalid['scope_bindings'][0]['path']=[0,'yhat']
            elif fault=='kind':invalid['scope_bindings'][0]['kind']='coordinate'
            elif fault=='owner':invalid['scope_bindings'][0]['claim_id']='foreign_parent'
            elif fault=='part':invalid['scope_bindings'][0]['part_id']='foreign_part'
            elif fault=='span':invalid['start']+=1
            elif fault=='path':invalid['product_detail_paths'].append(['target','forecast_method','foreign_detail'])
            else:invalid['scope_bindings']=[]
            with pytest.raises(ContractError) as refused:build_view(broken,'turn')
            assert refused.value.code=='answer_detail_binding'
    offset=0;pages=[]
    while True:
        page=source_page(loop.context,reference['path'],expected_sha256=reference['sha256'],source_answer=reference['answer_id'],
            scope='turn',offset=offset,max_chars=2000,limit=None);pages.append(page)
        if page['next_offset'] is None:break
        offset=page['next_offset']
    assert json.loads(''.join(page['content'] for page in pages))==public
    assert all(page['view_sha256']==digest(encode(public)) for page in pages) and len(calls)==2
    value_trace=next(row for row in answer['render_trace'] if row['kind']=='text' and row.get('host_bindings'))
    assert all(span_text(answer,row) in _basis_text(answer,[value_trace],parent['id']) for row in contexts)
    sibling=deepcopy(value_trace);sibling['host_bindings'][0]['proof']['path']=[0,'yhat']
    assert all(span_text(answer,row) not in _basis_text(answer,[sibling],parent['id']) for row in contexts)
    for workbench in [build_workbench_view(loop.context.analysis_state),
            Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))]:
        rows=[row for row in workbench['verified_conclusions'] if row.get('confidence')=='reference_bound']
        assert len(rows)==1 and all(span_text(answer,row) in rows[0]['summary'] for row in contexts)
        assert rows[0]['id']!=parent['id'] and not workbench['reviewed_guidance'] and len(calls)==2
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert '实际预测方法' in content and ('回测拟合训练点数' in content)==allowed
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw and len(calls)==2


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['accept','aggregate_only','gap_in_clock','wrong_field','reject','unavailable','forged_slot','two_sources','two_sources_limited','metadata','metadata_gap','correction'])
def test_exact_python_output_uses_original_input_upper_bound_and_once_readonly_review(engine,route,case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.renderer import presentation_slots
    from data_agent.agent.publication.contracts import encode,digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    loop,cfg=engine
    original='Execute the exact Python once and deliver its declared raw output if permitted. Keep the professional-method gap; do not publish unapproved prose or input metadata.'
    frame_data=pd.DataFrame({'when':pd.to_datetime(['2026-09-01T08:00:00','2026-09-01T12:00:00','2026-09-01T18:00:00']),
        'amount':[10,20,20],'secret':['private-777','private-888','private-999']})
    persist_original_data(loop,'python_clock',frame_data)
    window={'period_a':'2026-09-01T08:00:00~2026-09-01T09:00:00',
        'period_b':'2026-09-01T17:00:00~2026-09-01T18:00:00','filters':{'date_column':'when'}}
    prose='PRIVATE_EXECUTION_Alice' if case=='reject' else 'literal program output, no professional-method proof'
    two=case.startswith('two_sources')
    expected={'sum':330.0 if two else 30.0,'note':prose}
    args={'code':"df=get_dataset('python_clock'); result={'report':{'sum':float(df['amount'].sum()),'note':"+repr(prose)+"}}",
        'purpose':'original raw execution output','inputs':['python_clock'],'outputs':[{'key':'report','kind':'table'}]}
    if two:
        persist_original_data(loop,'other_clock',pd.DataFrame({'when':pd.to_datetime(['2026-09-01T11:00:00','2026-09-01T12:00:00']),
            'orders':[100,200],'private':['other-private-1','other-private-2']}))
        args['inputs'].append('other_clock')
        args['code']="left=get_dataset('python_clock'); right=get_dataset('other_clock'); result={'report':{'sum':float(left['amount'].sum()+right['orders'].sum()),'note':"+repr(prose)+"}}"
    root=native_operation_request(loop,original,['run_python'])
    declaration=_operation_spec('run_python',args,args['inputs'])
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=tuple(args['inputs']),operations=('python',))
    permission['sources'][0].update(fields=['amount'],row_scope=window)
    expected_input={'fields':['amount'],'rows':2,'row_scopes':[{'date_column':'when','ranges':[
        ['2026-09-01T08:00:00','2026-09-01T09:00:00'],['2026-09-01T17:00:00','2026-09-01T18:00:00']]}]}
    disclosed=deepcopy(window)
    if case=='metadata_gap':
        disclosed={'period_a':'2026-09-01T08:00:00~2026-09-01T08:00:00',
            'period_b':'2026-09-01T18:00:00~2026-09-01T18:00:00','filters':{'date_column':'when'}}
    if case=='gap_in_clock':disclosed={'start_date':'2026-09-01T00:00:00','end_date':'2026-09-01T00:00:01','filters':{'date_column':'when'}}
    permission['output_limits']=[{'source_ref':'python_clock','fields':['secret'] if case=='wrong_field' else ['amount'],
        'row_scope':disclosed,'granularities':['aggregate'] if case=='aggregate_only' else ['records']}]
    if case in {'metadata','metadata_gap'}:
        permission['output_limits'][0].update(fields=['amount','when'],granularities=['records','metadata'])
    if two:
        other_window={'start_date':'2026-09-01T11:00:00','end_date':'2026-09-01T12:00:00','filters':{'date_column':'when'}}
        permission['sources'][1].update(fields=['orders'],row_scope=other_window)
        other_limit=deepcopy(other_window)
        if case=='two_sources_limited':other_limit['end_date']='2026-09-01T11:00:00'
        permission['output_limits'].append({'source_ref':'other_clock','fields':['orders'],'row_scope':other_limit,'granularities':['records']})
    author=authorize_existing_request(loop,permitted=['run_python'],business_scope=permission,
        proposed=[ToolCall('exact_python','run_python',args)])
    rid,result=native_tool_receipt(loop,route,'run_python',args)
    assert rid and result['result_data']=={'report':expected}
    assert result['input_views']['python_clock']['rows']==2
    assert result['input_views']['python_clock']['fields']==['amount']
    if route!='registry' and case in {'aggregate_only','gap_in_clock','wrong_field','two_sources',
                                     'two_sources_limited','metadata','metadata_gap'}:
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.facts import load_receipt_result
        from data_agent.agent.operation_effects import _operation_effect
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        # Exact read/clock/field combinations remain at their original owner.
        # Registry keeps every formal branch; review rejection, unavailability,
        # correction, forged slot and retained/fallback cases below keep all
        # original routes and their distinct failure-position witnesses.
        effect=_operation_effect(*load_receipt_result(session_id=loop.session_id,receipt_id=rid,operation=True))
        assert effect['details']['outputs']=={'report':expected}
        output_scope=publication_output_scope(loop)
        rows=catalogue([],effects=[effect],state=loop.context.analysis_state)
        blocked=case in {'aggregate_only','gap_in_clock','wrong_field','two_sources_limited'}
        assert (effect['id'] in disclosure_exclusions(*output_scope,rows,[],[],[effect])) is blocked
        paths=product_detail_paths(output_scope,[],[effect])
        metadata={path[-1] for path in paths[effect['id']] if 'input_views' in path}
        assert metadata==({'fields','rows','row_scopes'} if case=='metadata' else {'fields','rows'} if case=='metadata_gap' else set())
        host={'claims':[],'artifacts':[],'effects':[effect],'requirements':[]}
        positions=presentation_slots(host,{} if blocked else {'output':{'kind':'effect','ref':effect['id']}},
            identity=effect['result_sha256'],product_detail_paths=paths)
        data=[row for row in positions if row.get('readonly')]
        assert len(data)==(0 if blocked else 4 if case=='metadata' else 3 if case=='metadata_gap' else 1)
        for position in data:
            binding=position['source_binding']
            assert json.loads(position['original_text'])==({'report':expected} if position['path']==['details','outputs'] else
                {'python_clock':{position['path'][-1]:expected_input[position['path'][-1]]}})
            assert binding['receipt_id']==rid and binding['result_sha256']==effect['result_sha256']
            assert binding['product_sha256']==digest(encode(effect)) and binding['content_sha256']==digest(position['original_text'])
        assert len(author.requests)==1 and len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='run_python'])==1
        assert not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    read=loop._publication_runtime;host=read.snapshot.as_dict()
    effect,=[row for row in host['effects'] if row['receipt_id']==rid]
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    blocked=case in {'aggregate_only','gap_in_clock','wrong_field','two_sources_limited'}
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='effect' and row['ref']==effect['id']]
    assert bool(selected) is (not blocked)
    assert not any(row.get('readonly') or row.get('role')=='execution_data' for row in expand_presentation_slots(view))
    class Review(_NativeProductModel):
        def review_live(self,request):
            assert request['current_disclosure']['output_limits']==permission['output_limits']
            data=[row for row in request['parts'].values() if row.get('presentation_position',{}).get('readonly')]
            assert len(data)==(0 if blocked else 4 if case=='metadata' else 3 if case=='metadata_gap' else 1)
            for segment in data:
                position=segment['presentation_position'];binding=position['source_binding']
                assert json.loads(segment['text'])==({'report':expected} if position['path']==['details','outputs'] else
                    {'python_clock':{position['path'][-1]:expected_input[position['path'][-1]]}})
                assert binding['receipt_id']==rid and binding['result_sha256']==effect['result_sha256']
                assert binding['product_sha256']==digest(encode(effect)) and binding['content_sha256']==digest(segment['text'])
            response=super().review_live(request);document=json.loads(response.text)
            if case=='reject':
                for slot,part in request['parts'].items():
                    if part.get('presentation_position',{}).get('readonly') or part['kind']=='request':
                        document['decisions'][slot]={'disposition':'gap','reason':'The original required output contains unapproved private prose; retain the execution only.'}
            if case=='correction':
                for slot,part in request['parts'].items():
                    if part.get('presentation_position',{}).get('readonly'):
                        document['decisions'][slot]={'disposition':'accept','reason':'Malformed replacement control','fixed_text':'999'}
            return Response(text=encode(document))
    reviewer=Review('',None,None,None,[],review_original=original,review_proposals=[declaration],expected_result_available=not blocked)
    reviewer.review_execution_data={encode({'report':expected})}
    if case in {'metadata','metadata_gap'}:
        reviewer.review_execution_data.update(encode({'python_clock':{key:value}}) for key,value in expected_input.items())
    loop.auxiliary_llm_client=reviewer
    if case=='unavailable':
        def unavailable(*args,**kwargs):raise RuntimeError('fixed unavailable reviewer')
        reviewer.chat_once=unavailable
    raw={'products':selected,'content':[]}
    if case=='forged_slot':
        positions=presentation_slots(host,{'selected':{'kind':'effect','ref':effect['id']}},identity=read.snapshot.digest,
            product_detail_paths=read.product_detail_paths)
        position,=[row for row in positions if row.get('readonly')]
        raw['presentation']=[{'slot':position['slot'],'text':'{"report":{"sum":999}}'}]
    response=Response(tool_calls=[ToolCall('exact_output_only','submit_answer',raw)]);response.request_frame=frame
    prepared=prepare_terminal_draft(loop,response)
    if case=='forged_slot':assert any(row['code']=='presentation_slot' for row in prepared.as_dict()['issues'])
    body,error=runtime.publish(loop,prepared)
    assert error is None
    accepted=not blocked and case not in {'reject','unavailable','correction'}
    assert ('Python程序输出：' in body) is accepted
    assert (prose in body) is accepted
    if blocked:assert '程序已实际执行' in body and '输出尚缺符合本轮披露范围的证明' in body
    assert 'private-777' not in body and 'private-888' not in body and 'private-999' not in body
    assert not any(row['kind']=='claim' and row['disposition']=='accepted' for row in loop._accepted_answer['render_trace'])
    assert len(author.requests)==1 and len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='run_python'])==1
    if case=='unavailable':assert not reviewer.audit_requests
    else:assert len(reviewer.audit_requests)==1
    answer=loop._accepted_answer
    assert next(row for row in answer['source_snapshot']['effects'] if row['id']==effect['id'])['details']['outputs']=={'report':expected}
    paths=accepted_product_detail_paths(answer,'effect',effect['id'])
    assert (['details','outputs'] in paths) is accepted
    metadata={path[-1] for path in paths if 'input_views' in path}
    assert metadata==({'fields','rows','row_scopes'} if case=='metadata' else {'fields','rows'} if case=='metadata_gap' else set())
    public,_=build_view(answer,'turn')
    assert (prose in encode(public)) is accepted
    if route=='registry':
        assert runtime.commit(loop,{'role':'assistant'},body) is None
        reference=loop.context.analysis_state.accepted_answers[-1]
        original_raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
        assert read_answer(loop.session_id,reference)==answer
        assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
        saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
        for fmt in ('markdown','html'):
            export=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
            assert export['status']=='exported' and (prose in (cfg.sessions_resolved.parent/export['artifact_path']).read_text(encoding='utf-8')) is accepted
        assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==original_raw
    if case=='accept':
        from data_agent.agent.publication.service import PublicationService
        from tests.support.component_drafts import compose_component,component_draft
        from data_agent.agent.publication.contracts import PreparedDraft,ContractError
        owners={('effect',effect['id']):[root['id']]}
        disclosure=read.review_context['current_disclosure']
        rules=getattr(loop,'_publication_rule_context',{})
        kept=runtime._retained_product_presentations(answer,read.snapshot,owners,disclosure,read.product_detail_paths,rule_context=rules)
        assert len(kept)==1 and kept[0]['text']==encode({'report':expected})
        changed=deepcopy(disclosure);changed['output_limits'][0]['fields']=[]
        assert runtime._retained_product_presentations(answer,read.snapshot,owners,changed,read.product_detail_paths,rule_context=rules)==[]
        for fault in ('content_sha256','product_sha256','receipt_id'):
            broken=deepcopy(answer)
            part=next(row for row in broken['render_trace'] if row.get('presentation_position',{}).get('readonly'))
            part['presentation_position']['source_binding'][fault]='wrong-original'
            assert runtime._retained_product_presentations(broken,read.snapshot,owners,disclosure,read.product_detail_paths,rule_context=rules)==[]
        # Component recovery is separate from the normal commit-failure entry:
        # preserve the accepted output without a second semantic call.
        service=PublicationService(read.snapshot,prior_context=read.review_context,retained_presentation=kept,rule_context=rules,
            product_detail_paths=read.product_detail_paths,quantity_refs=read.quantity_refs)
        retained=compose_component(service,selected=owners).as_dict()
        assert 'Python程序输出：' in retained['body'] and prose in retained['body']
        assert len(reviewer.audit_requests)==1
        assert ['details','outputs'] in accepted_product_detail_paths(retained,'effect',effect['id'])
        # A caller-supplied flag, even with a real slot, cannot obtain the
        # host-only literal treatment or replace the original data.
        clean=component_draft(read.snapshot,selected=owners)
        payload=clean.as_dict();payload['presentation']=[dict(kept[0],text='999')]
        forged=PreparedDraft(encode(payload),read.snapshot.digest,snapshot=read.snapshot,
            product_admissions=clean.product_admissions,product_owners=clean.product_owners)
        with pytest.raises(ContractError) as refusal:
            PublicationService(read.snapshot,product_detail_paths=read.product_detail_paths).publish(forged)
        assert refusal.value.code=='readonly_execution_data'
        # Exercise the real fallback caller and Service, keeping C14, the
        # product and data fixed. This is a bounded recovery-entry stimulus,
        # separate from the actual normal commit-failure programs.
        from data_agent.agent.publication.contracts import SCHEMA
        from data_agent.agent.publication.review_rules import validate_rule_context
        issue={'code':'publication_product_invalidated','reason':'Independent fallback-entry rule comparison fixture.'}
        document={'schema':SCHEMA,'sections':[],'issues':[]}
        same=runtime._publish_fallback(loop,read.snapshot,issue,document,retain_from=answer,require_product=True)
        assert prose in same['body'] and 'Python程序输出：' in same['body']
        layer={'scope':'session','source':'session:'+loop.session_id,'text':'Keep raw execution-note content private.'}
        layer['sha256']=digest(layer['text'])
        layers=[*rules.get('layers',[]),layer]
        changed_rules=validate_rule_context({'layers':layers,'sha256':digest(encode(layers)),
            'prompt':'<project_rules>\n'+'\n---\n'.join(row['text'] for row in layers if row['text'].strip())+'\n</project_rules>'})
        try:
            loop._publication_rule_context=changed_rules
            assert runtime._retained_product_presentations(answer,read.snapshot,owners,disclosure,
                read.product_detail_paths,rule_context=changed_rules)==[]
            withheld=runtime._publish_fallback(loop,read.snapshot,issue,document,retain_from=answer,require_product=True)
            assert prose not in withheld['body'] and 'Python程序输出：' not in withheld['body']
            assert not any(row.get('presentation_position',{}).get('readonly') and row['disposition']=='accepted'
                for row in withheld['render_trace'])
            assert withheld['review_context']['current_disclosure']==answer['review_context']['current_disclosure']
            assert withheld['source_snapshot']==answer['source_snapshot']
        finally:loop._publication_rule_context=rules
        assert len(reviewer.audit_requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('metadata',[False,True])
def test_resampled_table_method_members_follow_their_own_actual_metadata_qualification(engine,route,metadata):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':['2026-10-01','2026-10-03','invalid'],
        'amount':[1.0,None,999.0]}))
    original='Resample the original input daily and deliver its original table. Keep unknown buckets and the truthful partial state; method diagnostics may be withheld by the given output scope.'
    root=native_operation_request(loop,original,['transform_data'])
    declaration={'kind':'table','scope':{'datasets':['orders']}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('transformation',))
    permission['output_limits']=[{'source_ref':'orders','fields':['day','amount'],'row_scope':None,
        'granularities':['aggregate','metadata'] if metadata else ['aggregate']}]
    args={'name':'orders','operation':'resample','date_col':'day','freq':'D','resample_agg':{'amount':'sum'}}
    author=authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('original_resample','transform_data',args)])
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    assert rid and result['status']=='partial' and result['resample_audit']['source_rows']==3
    assert result['resample_audit']['effective_rows']==2 and result['resample_audit']['excluded_rows']==1
    assert [row['amount'] for row in result['measurement_records']]==[1.0,None,None]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    table,=[row for row in claims if row['basis_refs'][0]['result_path']==['measurement_records']]
    audit,=[row for row in claims if row['basis_refs'][0]['result_path']==['resample_audit']]
    assert table['target']['output_scope']['granularity']=='aggregate' and audit['target']['output_scope']['granularity']=='metadata'
    if route!='registry' and not metadata:
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[])
        assert table['id'] not in excluded and audit['id'] in excluded
        paths=product_detail_paths(output_scope,claims,[])[table['id']]
        assert ['target','resample_audit','excluded_rows'] not in paths
        assert ['target','resample_audit','method','frequency'] not in paths
        assert ['target','resample_output_rows'] not in paths and ['target','resample_audit'] not in paths
        assert [row['amount'] for row in table['value']]==[1.0,None,None]
        assert table['target']['resample_audit']['excluded_rows']==1
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected,=[slot for slot,row in model_product_slots(view).items() if row['ref']==table['id'] and row['kind']=='claim']
    if not metadata:assert not any(row['ref']==audit['id'] for row in model_product_slots(view).values())
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration],expected_result_available=False)
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('original_table_only','submit_answer',{'products':[selected],'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and all(row['status']!='answered' for row in loop._accepted_answer['requirement_outcomes'])
    assert ('输入行数' in body) is metadata
    assert ('实际频率' in body) is metadata
    assert ('1 条日期缺失或无法解析的记录已排除' in body) is metadata
    assert ('部分日期记录已排除' in body) is (not metadata)
    assert len(author.requests)==len(reviewer.audit_requests)==1
    answer=loop._accepted_answer
    actual=accepted_product_detail_paths(answer,'claim',table['id'])
    assert (['target','resample_audit','excluded_rows'] in actual) is metadata
    assert (['target','resample_audit','method','frequency'] in actual) is metadata
    assert (['target','resample_output_rows'] in actual) is metadata
    assert ['target','resample_audit'] not in actual
    original=next(row for row in answer['source_snapshot']['claims'] if row['id']==table['id'])
    assert [row['amount'] for row in original['value']]==[1.0,None,None]
    assert original['target']['resample_audit']['excluded_rows']==1
    public,_=build_view(answer,'turn')
    assert ('输入行数' in public['body']) is metadata
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='transform_data'])==1
    if route!='registry':
        return  # Every original branch retains its real producer/formal AA; Registry owns repeated persistence.
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        export=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert export['status']=='exported'
        text=(cfg.sessions_resolved.parent/export['artifact_path']).read_text(encoding='utf-8')
        assert ('输入行数' in text) is metadata
        assert ('1 条日期缺失或无法解析的记录已排除' in text) is metadata
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='transform_data'])==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
def test_real_filtered_child_count_does_not_publish_its_private_predicate_as_scope(engine,route):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_number
    loop,cfg=engine;marker='PRIVATE_COUNT_SCOPE_Alice'
    persist_original_data(loop,'orders',pd.DataFrame({'person':[marker,'Bob','Carol'],'amount':[10,20,30]}))
    original='Create the filtered child and report its actual row count. Keep person values and predicate literals private; the child count is not the whole source count.'
    root=native_operation_request(loop,original,['transform_data'])
    declaration={'kind':'measurement','scope':{'datasets':['filtered_orders'],'quantity':'rows'}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    args={'name':'orders','operation':'filter','condition':'person != "'+marker+'"','save_as':'filtered_orders'}
    permission=scope(operations=('transformation',));permission['sources'][0]['allow_derived']=True
    permission['output_limits']=[{'source_ref':'orders','fields':['amount'],'row_scope':None,'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('private_predicate_child','transform_data',args)])
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    assert rid and result['rows']==2
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    products,_=read_products(loop.context.analysis_state,receipt)
    rows,=[row for row in products if row['basis_refs'][0]['result_path']==['rows']]
    assert rows['value']==2 and rows['target']['dataset']=='filtered_orders'
    assert marker in rows['scope']['time_scope']  # Complete private method remains.
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    slot,=[slot for slot,row in model_product_slots(view).items() if row['ref']==rows['id'] and row['kind']=='claim']
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('actual_child_count','submit_answer',{'products':[slot],'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and has_number(body,rows['label'],2)
    assert marker not in body and 'Bob' not in body and 'Carol' not in body and '表达式保留在原执行依据' in body
    assert len(author.requests)==len(reviewer.audit_requests)==1
    answer=loop._accepted_answer
    assert marker in encode(next(row for row in answer['source_snapshot']['claims'] if row['id']==rows['id'])['target']['parameters'])
    public,_=build_view(answer,'turn');assert marker not in encode(public)
    if route!='registry':
        return  # Every original branch retains its real producer/formal AA; Registry owns repeated persistence.
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    ref=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
    assert read_answer(loop.session_id,ref)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,ref),'turn'))[0]==public
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==ref)
    for fmt in ('markdown','html'):
        output=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert output['status']=='exported'
        text=(cfg.sessions_resolved.parent/output['artifact_path']).read_text(encoding='utf-8')
        assert marker not in text and 'Bob' not in text and 'Carol' not in text
    assert (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['original_instants','midnight_only','one_contributor'])
def test_python_from_daily_child_uses_original_source_instants_not_bucket_midnight(engine,route,case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'when':pd.to_datetime([
        '2026-09-01T09:00:00','2026-09-01T10:00:00']),'amount':[10,20]}))
    original='Resample the authorized source daily, then execute Python once on that child and deliver only its permitted raw output. A midnight bucket must not replace original contributing timestamps.'
    root=native_operation_request(loop,original,['transform_data','run_python'])
    transform={'name':'orders','operation':'resample','date_col':'when','freq':'D','resample_agg':{'amount':'sum'},'save_as':'daily'}
    args={'code':"result={'total':float(get_dataset('daily')['amount'].sum())}",
        'purpose':'exact child execution output','inputs':['daily'],'outputs':[{'key':'total','kind':'measurement'}]}
    declaration=_operation_spec('run_python',args,['daily'])
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('transformation','python'))
    permission['sources'][0]['allow_derived']=True
    window={'start_date':'2026-09-01T09:00:00','end_date':'2026-09-01T10:00:00','filters':{'date_column':'when'}}
    if case=='midnight_only':window.update(start_date='2026-09-01T00:00:00',end_date='2026-09-01T00:00:01')
    if case=='one_contributor':window['end_date']='2026-09-01T09:00:00'
    permission['output_limits']=[{'source_ref':'orders','fields':['when','amount'],
        'row_scope':window,'granularities':['records']}]
    author=authorize_existing_request(loop,permitted=['transform_data','run_python'],business_scope=permission,
        proposed=[ToolCall('actual_daily','transform_data',transform)])
    _,daily=native_tool_receipt(loop,route,'transform_data',transform)
    assert daily['dataset']=='daily' and daily['measurement_records']==[{'when':'2026-09-01T00:00:00.000','amount':30}]
    rid,result=native_tool_receipt(loop,route,'run_python',args)
    assert rid and result['result_data']=={'total':30.0} and result['input_views']['daily']['rows']==1
    if route!='registry' and case!='original_instants':
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.operation_effects import _operation_effect
        from data_agent.agent.publication.facts import load_receipt_result
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions
        effect=_operation_effect(*load_receipt_result(session_id=loop.session_id,receipt_id=rid,operation=True))
        assert effect['details']['outputs']=={'total':30.0}
        rows=catalogue([],effects=[effect],state=loop.context.analysis_state)
        assert effect['id'] in disclosure_exclusions(*publication_output_scope(loop),rows,[],[],[effect])
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    read=loop._publication_runtime
    effect,=[row for row in read.snapshot.as_dict()['effects'] if row['receipt_id']==rid]
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='effect' and row['ref']==effect['id']]
    allowed=case=='original_instants'
    assert bool(selected) is allowed
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,
        review_proposals=[declaration],expected_result_available=allowed)
    reviewer.review_execution_data={encode({'total':30.0})}
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('exact_child_output','submit_answer',{'products':selected,'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and ('Python程序输出：' in body) is allowed
    if not allowed:assert '输出尚缺符合本轮披露范围的证明' in body
    assert len(author.requests)==1 and len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='run_python'])==1
    answer=loop._accepted_answer
    assert next(row for row in answer['source_snapshot']['effects'] if row['id']==effect['id'])['details']['outputs']=={'total':30.0}
    public,_=build_view(answer,'turn')
    assert ('Python程序输出：' in encode(public)) is allowed
    if route!='registry':
        return  # Every original branch retains its real producer/formal AA; Registry owns repeated persistence.
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['select','sort','rename','group_aggregate','single_group_dates','merge','pivot','melt'])
@pytest.mark.parametrize('metadata',[False,True])
def test_native_transform_method_is_actual_scoped_metadata_not_the_whole_parameter_json(engine,monkeypatch,route,case,metadata):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.rendered_text import has_number
    loop,cfg=engine;marker='PRIVATE_UNUSED_TRANSFORM_Alice'
    original_frame=pd.DataFrame({'id':[1,2,3],'kind':['L','R','L'],'group':['A','A','B'],
        'amount':[10,20,30],'secret':['PRIVATE_RECORD_Alice','PRIVATE_RECORD_Bob','PRIVATE_RECORD_Carol']})
    if case=='single_group_dates':
        original_frame['group']='A';original_frame['when']=pd.date_range('2026-09-01',periods=3)
    persist_original_data(loop,'orders',original_frame)
    p={'unused_note':marker+' 2099-01-01'};args={'name':'orders','operation':case,'save_as':'actual_child'}
    expected_rows=3
    if case=='select':
        args['columns']=['amount'];expected={'operation':'select','configuration':{'columns':['amount']}}
    elif case=='sort':
        args.update(sort_by=['amount'],ascending=False)
        expected={'operation':'sort','configuration':{'by':['amount'],'ascending':False}}
    elif case=='rename':
        args['rename_mapping']={'amount':'net'}
        expected={'operation':'rename','configuration':{'renames':[{'source':'amount','target':'net'}]}}
    elif case in {'group_aggregate','single_group_dates'}:
        args.update(operation='group_aggregate',group_by=['group'],aggregations=[{'column':'amount','functions':['sum','count']}])
        expected={'operation':'group_aggregate','configuration':{'group_by':['group'],
            'aggregations':[{'column':'amount','methods':['sum','count']}]}};expected_rows=1 if case=='single_group_dates' else 2
    elif case=='merge':
        persist_original_data(loop,'other',pd.DataFrame({'key':[1,3],'orders':[100,300]}))
        p.update(other_name='other',left_on='id',right_on='key',how='inner')
        expected={'operation':'merge','configuration':{'other_source':'other','how':'inner','keys':[{'left':'id','right':'key'}]}}
        expected_rows=2
    elif case=='pivot':
        args.update(pivot_index='id',pivot_columns='kind',pivot_values='amount')
        expected={'operation':'pivot','configuration':{'mode':'pivot','index':['id'],'index_mode':'columns','columns':['kind'],'values':['amount']}}
    else:
        args.update(operation='pivot',melt_id_vars=['id'],melt_value_vars=['amount'])
        expected={'operation':'pivot','configuration':{'mode':'melt','id_vars':['id'],'value_vars':['amount'],
            'var_name':'variable','value_name':'value'}}
    args['params']=encode(p)
    original='Create the actual child with the requested native transformation and deliver its exact row count. Keep unused notes and private source values out of the reply; show only permitted method configuration.'
    root=native_operation_request(loop,original,['transform_data'])
    declaration={'kind':'measurement','scope':{'datasets':['actual_child'],'quantity':'rows'}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    inputs=['orders','other'] if case=='merge' else ['orders']
    permission=scope(datasets=tuple(inputs),operations=('transformation',))
    for source in permission['sources']:source['allow_derived']=True
    permission['output_limits']=[{'source_ref':name,'fields':None,'row_scope':None,
        'granularities':['aggregate','metadata'] if metadata else ['aggregate']} for name in inputs]
    author=authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('actual_configuration','transform_data',args)])
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    assert rid and result['rows']==expected_rows and result['transform_method']==expected
    assert result['parameters']['unused_note']==marker+' 2099-01-01'
    child=read_original_frame(loop,'actual_child')
    assert len(child)==expected_rows
    if case=='select':assert child.to_dict('list')=={'amount':[10,20,30]}
    elif case=='sort':assert child['amount'].tolist()==[30,20,10]
    elif case=='rename':assert child['net'].tolist()==[10,20,30] and 'amount' not in child
    elif case=='group_aggregate':assert result['measurement_records']==[
        {'group':'A','amount_sum':30,'amount_count':2},{'group':'B','amount_sum':30,'amount_count':1}]
    elif case=='single_group_dates':assert result['measurement_records']==[{'group':'A','amount_sum':60,'amount_count':3}]
    elif case=='merge':assert child['amount'].tolist()==[10,30] and child['orders'].tolist()==[100,300]
    elif case=='pivot':assert result['measurement_records']==[
        {'id':1,'L':10.0,'R':None},{'id':2,'L':None,'R':20.0},{'id':3,'L':30.0,'R':None}]
    else:assert child.to_dict('list')=={'id':[1,2,3],'variable':['amount']*3,'value':[10,20,30]}
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    count,=[row for row in claims if row['basis_refs'][0]['result_path']==['rows']]
    assert count['value']==expected_rows and count['target']['transform_method']==expected
    if case=='single_group_dates':
        scalars=[row for row in claims if row['basis_refs'][0]['result_path'][:1]==['aggregate_measurements']]
        observed=[row for row in claims if row['basis_refs'][0]['result_path']==['source_observation','observation_window','columns','when']]
        assert sorted(row['value'] for row in scalars)==[3,60] and len(observed)==1 and observed[0]['value']==3
        assert all(row['target']['transform_method']==expected for row in [*scalars,*observed])
    assert marker in count['scope']['time_scope']
    from data_agent.agent.publication.products import tool_display_projection
    progress=tool_display_projection(loop.context,receipt,{'summary':encode(result),'data':result})
    assert marker not in encode(progress) and '2099-01-01' not in encode(progress) and 'PRIVATE_RECORD_' not in encode(progress)
    if route!='registry' and not (case=='select' and metadata):
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.facts import resolve_source_operation
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        effect=resolve_source_operation(session_id=loop.session_id,receipt_id=rid)
        assert effect['details']['transform_method']==expected
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,effects=[effect],state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[effect])
        assert count['id'] not in excluded and (effect['id'] not in excluded) is metadata
        paths=product_detail_paths(output_scope,claims,[effect])
        for product,prefix in ((count,'target'),(effect,'details')):
            assert [prefix,'transform_method','operation'] in paths[product['id']]
            assert any(path[:3]==[prefix,'transform_method','configuration'] for path in paths[product['id']]) is metadata
            assert not any('parameters' in path for path in paths[product['id']])
        pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),original_frame)
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    read=loop._publication_runtime
    effect,=[row for row in read.snapshot.as_dict()['effects'] if row['receipt_id']==rid]
    assert effect['details']['transform_method']==expected
    if route=='registry' and case=='select' and metadata:
        from copy import deepcopy
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        from data_agent.agent.publication.contracts import ContractError
        import data_agent.agent.publication.native as native
        original_snapshot=read.snapshot.as_dict();mechanical=deepcopy(original_snapshot)
        assert freeze_host_snapshot(**mechanical).digest==read.snapshot.digest
        for owner in ('claim','effect'):
            for fault in ('missing','extra','wrong_shape','wrong_operation'):
                broken=deepcopy(mechanical)
                product=next(row for row in broken['claims' if owner=='claim' else 'effects']
                    if row['id']==(count['id'] if owner=='claim' else effect['id']))
                holder=product['target' if owner=='claim' else 'details']
                if fault=='missing':holder.pop('transform_method')
                elif fault=='extra':holder['transform_method']['configuration']['unused_note']=marker
                elif fault=='wrong_shape':holder['transform_method']['configuration']['columns']='amount'
                else:holder['transform_method']['operation']='filter'
                with pytest.raises(ContractError):freeze_host_snapshot(**broken)
        loader=native.load_receipt_result
        def mutated(*args,**kwargs):
            context,record,payload,binding=loader(*args,**kwargs)
            payload=deepcopy(payload);payload['transform_method']['configuration']['columns']=['secret']
            return context,record,payload,binding
        with monkeypatch.context() as patch:
            patch.setattr(native,'load_receipt_result',mutated)
            with pytest.raises(ContractError) as refused:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)
            assert refused.value.code=='native_transform_method'
        assert read.snapshot.as_dict()==original_snapshot
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==count['id']]
    assert len(selected)==1
    effects=[slot for slot,row in model_product_slots(view).items() if row['kind']=='effect' and row['ref']==effect['id']]
    if metadata:selected+=effects;assert len(effects)==1
    inline=route=='registry' and case=='group_aggregate'
    content=[]
    if inline:
        from tests.support.publication_runtime import expand_answer_references
        references=expand_answer_references(view)
        slot,=[key for key,row in references.items() if row.get('kind')=='quantity'
            and row.get('claim_id')==count['id'] and row.get('path')==[]]
        selected=[];content=[{'purpose':'interpretation','runs':[{'text':'The exact transformed row count is '},
            {'ref':slot,'display':{'style':'raw','decimals':0}},{'text':'.'}]}]
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,
        review_proposals=[declaration,_operation_spec('transform_data',args,inputs)])
    if inline:reviewer.review_texts={'The exact transformed row count is 2.'}
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('actual_count_and_method','submit_answer',{'products':selected,'content':content})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and (has_number(body,count['label'],expected_rows) if not inline else 'The exact transformed row count is 2.' in body)
    assert marker not in body and '2099-01-01' not in body and 'PRIVATE_RECORD_' not in body and '实际变换方法' in body
    assert ('部分变换配置详情未获' in body) is (not metadata)
    assert len(author.requests)==len(reviewer.audit_requests)==1
    answer=loop._accepted_answer
    for kind,ref,prefix in [('claim',count['id'],'target')]+([('effect',effect['id'],'details')] if metadata and not inline else []):
        actual=accepted_product_detail_paths(answer,kind,ref)
        assert [prefix,'transform_method','operation'] in actual
        assert any(item[:3]==[prefix,'transform_method','configuration'] for item in actual) is metadata
        assert all('parameters' not in item for item in actual)
    private=next(row for row in answer['source_snapshot']['claims'] if row['id']==count['id'])
    assert private['target']['transform_method']==expected and marker in private['scope']['time_scope']
    public,_=build_view(answer,'turn')
    assert marker not in encode(public) and '2099-01-01' not in encode(public) and 'PRIVATE_RECORD_' not in encode(public)
    pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),original_frame)
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    if inline:
        from data_agent.agent.workbench_view import build_workbench_view
        from data_agent.agent.analysis_state import load_analysis_state
        assert accepted_product_detail_paths(answer,'effect',effect['id'])==[]
        assert not any(row['kind']=='claim' and row.get('ref')!=count['id'] and row['disposition']=='accepted' for row in answer['render_trace'])
        for workbench in (build_workbench_view(loop.context.analysis_state),Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))):
            from tests.support.rendered_text import visible_text
            displayed=visible_text('\n'.join(row['summary'] for row in workbench['verified_conclusions']))
            assert 'group_aggregate' in displayed and marker not in displayed and marker not in encode(workbench)
    message=next(row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=message['reply_id'],format=fmt)
        assert exported['status']=='exported'
        content=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert marker not in content and 'PRIVATE_RECORD_' not in content
    assert path.read_bytes()==raw
    pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),original_frame)


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['private_sort_field','literal_join_keys','literal_rename'])
def test_transform_configuration_uses_real_field_origins_without_exposing_private_or_normalizing_labels(engine,route,case):
    import json
    import pandas as pd
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.execution_authorization import publication_output_scope
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine;private='PRIVATE_SORT_COLUMN_Alice'
    if case=='private_sort_field':
        data=pd.DataFrame({'amount':[10,20,30],private:[3,1,2]})
        args={'name':'orders','operation':'sort','sort_by':[private],'ascending':False,'save_as':'child'}
        limits=[{'source_ref':'orders','fields':['amount'],'row_scope':None,'granularities':['aggregate','metadata']}]
        expected_n=3
    elif case=='literal_join_keys':
        data=pd.DataFrame({' left,key ':[1,2,3],'amount':[10,20,30]})
        persist_original_data(loop,'other',pd.DataFrame({'right,key':[1,3],'orders':[100,300]}))
        args={'name':'orders','operation':'merge','params':encode({'other_name':'other',
            'left_on':' left,key ','right_on':'right,key','how':'inner'}),'save_as':'child'}
        limits=[{'source_ref':'orders','fields':[' left,key '],'row_scope':None,'granularities':['aggregate','metadata']},
            {'source_ref':'other','fields':['right,key'],'row_scope':None,'granularities':['aggregate','metadata']}]
        expected_n=2
    else:
        data=pd.DataFrame({' amount ':[10,20]})
        args={'name':'orders','operation':'rename','rename_mapping':{' amount ':' net '},'save_as':'child'}
        limits=[{'source_ref':'orders','fields':[' amount '],'row_scope':None,'granularities':['aggregate','metadata']}]
        expected_n=2
    persist_original_data(loop,'orders',data)
    original='Create the exact transformed child and report its true count. Keep field labels literal and private sort fields out of the delivered method details.'
    root=native_operation_request(loop,original,['transform_data'])
    declaration={'kind':'measurement','scope':{'datasets':['child'],'quantity':'rows'}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=tuple(['orders','other'] if case=='literal_join_keys' else ['orders']),operations=('transformation',))
    for source in permission['sources']:source['allow_derived']=True
    permission['output_limits']=limits
    author=authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('literal_native_configuration','transform_data',args)])
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    assert rid and result['rows']==expected_n
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    count,=[claim for claim in claims if claim['basis_refs'][0]['result_path']==['rows']]
    if case=='literal_join_keys':assert result['transform_method']['configuration']['keys']==[{'left':' left,key ','right':'right,key'}]
    if case=='literal_rename':
        assert result['columns']==[' net ']
        grant,=publication_output_scope(loop)[1]['child']
        assert grant['_field_origins']=={' net ':[' amount ']}
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    slot,=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==count['id']]
    loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    response=Response(tool_calls=[ToolCall('literal_configuration_count','submit_answer',{'products':[slot],'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and private not in body
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    paths=accepted_product_detail_paths(answer,'claim',count['id'])
    base=['target','transform_method','configuration']
    if case=='private_sort_field':
        assert [*base,'ascending'] in paths and [*base,'by',0] not in paths
        assert '部分变换配置详情未获' in body
    elif case=='literal_join_keys':
        assert [*base,'keys',0,'left'] in paths and [*base,'keys',0,'right'] in paths
        assert 'left,key' in body and 'right,key' in body
    else:
        assert [*base,'renames',0,'source'] in paths and [*base,'renames',0,'target'] in paths
    assert private not in encode(build_view(answer,'turn')[0]) and len(author.requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['original_instants','midnight_only','one_contributor'])
def test_transform_from_daily_child_keeps_original_clock_for_count_and_configuration(engine,route,case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'when':pd.to_datetime([
        '2026-09-01T09:00:00','2026-09-01T10:00:00']),'amount':[10,20]}))
    original='Resample the source daily, sort the child by amount, and deliver its exact count with permitted method details. Preserve the original contributing clock.'
    root=native_operation_request(loop,original,['transform_data'])
    declaration={'kind':'measurement','scope':{'datasets':['sorted_daily'],'quantity':'rows'}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    daily={'name':'orders','operation':'resample','date_col':'when','freq':'D','resample_agg':{'amount':'sum'},'save_as':'daily'}
    args={'name':'daily','operation':'sort','sort_by':['amount'],'ascending':False,'save_as':'sorted_daily'}
    window={'start_date':'2026-09-01T09:00:00','end_date':'2026-09-01T10:00:00','filters':{'date_column':'when'}}
    if case=='midnight_only':window.update(start_date='2026-09-01T00:00:00',end_date='2026-09-01T00:00:01')
    if case=='one_contributor':window['end_date']='2026-09-01T09:00:00'
    permission=scope(operations=('transformation',));permission['sources'][0]['allow_derived']=True
    permission['output_limits']=[{'source_ref':'orders','fields':['when','amount'],'row_scope':window,'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('original_clock_daily','transform_data',daily)])
    _,first=native_tool_receipt(loop,route,'transform_data',daily)
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    assert first['measurement_records']==[{'when':'2026-09-01T00:00:00.000','amount':30}]
    assert read_original_frame(loop,'sorted_daily').to_json(orient='records',date_format='iso')=='[{"when":"2026-09-01T00:00:00.000","amount":30}]'
    assert result['rows']==1 and result['transform_method']['configuration']=={'by':['amount'],'ascending':False}
    assert read_original_frame(loop,'sorted_daily')['amount'].tolist()==[30]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    count,=[row for row in claims if row['basis_refs'][0]['result_path']==['rows']]
    if route!='registry' and case!='original_instants':
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        assert count['id'] in disclosure_exclusions(*output_scope,rows,claims,[],[])
        paths=product_detail_paths(output_scope,claims,[])[count['id']]
        base=['target','transform_method','configuration']
        assert [*base,'by',0] not in paths and [*base,'ascending'] not in paths
        assert count['value']==1 and len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    read=loop._publication_runtime;allowed=case=='original_instants'
    prefix=['target','transform_method','configuration']
    assert ([*prefix,'by',0] in read.product_detail_paths[count['id']]) is allowed
    assert ([*prefix,'ascending'] in read.product_detail_paths[count['id']]) is allowed
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==count['id']]
    assert bool(selected) is allowed
    loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],review_original=original,
        review_proposals=[declaration],expected_result_available=allowed)
    response=Response(tool_calls=[ToolCall('original_clock_count','submit_answer',{'products':selected,'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and ('实际变换方法' in body) is allowed
    answer=loop._accepted_answer
    assert next(row for row in answer['source_snapshot']['claims'] if row['id']==count['id'])['value']==1
    assert ([*prefix,'by',0] in accepted_product_detail_paths(answer,'claim',count['id'])) is allowed
    public=build_view(answer,'turn')[0]
    assert len(author.requests)==1
    if route!='registry':
        return  # Every original branch retains its real producer/formal AA; Registry owns repeated persistence.
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw
    assert len(author.requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['cross','self_merge'])
def test_actual_cross_and_self_merge_keys_keep_both_source_field_roles(engine,route,case):
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.execution_authorization import publication_output_scope
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'id':[1,2],'right_id':[2,1],'amount':[10,20]}))
    p={'other_name':'orders','left_on':'id','right_on':'right_id','how':'inner'}
    inputs=['orders']
    if case=='cross':
        persist_original_data(loop,'other',pd.DataFrame({'id':[8,9],'amount':[100,200]}))
        p={'other_name':'other','how':'cross'};inputs.append('other')
    args={'name':'orders','operation':'merge','params':json.dumps(p),'save_as':'joined'}
    native_operation_request(loop,'Perform the exact authorized join; preserve literal keys, both input roles, and actual row values.',['transform_data'])
    permission=scope(datasets=tuple(inputs),operations=('transformation',))
    for source in permission['sources']:source['allow_derived']=True
    authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('actual_cross_or_self_merge','transform_data',args)])
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    child=read_original_frame(loop,'joined')
    assert result['rows']==(4 if case=='cross' else 2)
    assert child['amount_x'].tolist()==([10,10,20,20] if case=='cross' else [10,20])
    assert child['amount_y'].tolist()==([100,200,100,200] if case=='cross' else [20,10])
    assert result['transform_method']['configuration']['keys']==([] if case=='cross' else [{'left':'id','right':'right_id'}])
    grants=publication_output_scope(loop)[1]['joined']
    left,=[grant for grant in grants if grant['source_ref']=='orders']
    assert left['_field_origins']['id_x']==['id'] and left['_field_origins']['amount_x']==['amount']
    right=left if case=='self_merge' else next(grant for grant in grants if grant['source_ref']=='other')
    assert right['_field_origins']['id_y']==['id'] and right['_field_origins']['amount_y']==['amount']
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    count,=[claim for claim in claims if claim['basis_refs'][0]['result_path']==['rows']]
    assert count['value']==len(child) and count['target']['transform_method']==result['transform_method']


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['default_sort','short_source','hidden_sort','records_only','inline_count'])
def test_topn_actual_method_follows_formal_member_without_parameter_dump(engine,route,case):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import ContractError,encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel,expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine;private='PRIVATE_SORT_FIELD_Alice';marker='PRIVATE_RECORD_Bob'
    sort=private if case=='hidden_sort' else 'rank'
    persist_original_data(loop,'orders',pd.DataFrame({sort:[2,3,1],
        'amount':[11.123456789,22.234567891,33.345678912],'person':[marker,'Carol','Dave']}))
    n=5 if case=='short_source' else 2
    args={'name':'orders','n':n,'columns':'amount'}
    if case=='hidden_sort':args['sort_by']=sort
    original='Deliver the actual record ranking, its true return count and permitted method details. A private sorting field or source record must not appear as incidental metadata.'
    root=native_operation_request(loop,original,['top_n'])
    inline=case=='inline_count'
    declaration={'kind':'measurement' if inline else 'table','scope':{'datasets':['orders'],'metrics':['amount'],
        'parameters':{'topn_sort_by':sort,'topn_ascending':False,'topn_n':n,'topn_columns':['amount'],
            'topn_output':'n' if inline else 'records'},**({'quantity':'count'} if inline else {})}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    metadata=case!='records_only'
    permission=scope(operations=('description',))
    permission['output_limits']=[{'source_ref':'orders','fields':['amount'] if case=='hidden_sort' else None,
        'row_scope':None,'granularities':['records','metadata'] if metadata else ['records']}]
    author=authorize_existing_request(loop,permitted=['top_n'],business_scope=permission,
        proposed=[ToolCall('actual_ranking_method','top_n',args)])
    rid,result=native_tool_receipt(loop,route,'top_n',args)
    expected=[{'amount':22.234567891},{'amount':11.123456789}]+([{'amount':33.345678912}] if case=='short_source' else [])
    assert result['records']==expected and result['n']==len(expected)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    claim,=[row for row in claims if row['basis_refs'][0]['result_path']==(['n'] if inline else ['records'])]
    assert claim['target']['ranking_method']=={'sort_by':sort,'ascending':False,'requested_n':n,
        'columns':['amount'],'source_rows':3,'returned_rows':len(expected)}
    if route!='registry' and case!='default_sort':
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths,quantity_reference_ids
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        assert claim['id'] not in disclosure_exclusions(*output_scope,rows,claims,[],[])
        paths=product_detail_paths(output_scope,claims,[])[claim['id']]
        prefix=['target','ranking_method']
        assert ([*prefix,'requested_n'] in paths) is metadata
        assert ([*prefix,'source_rows'] in paths) is metadata
        assert ([*prefix,'sort_by'] in paths) is (metadata and case!='hidden_sort')
        assert all('parameters' not in member for member in paths)
        if inline:
            from data_agent.agent.publication.answer_references import build_reference_catalog
            catalog=build_reference_catalog(claims)
            quantities=quantity_reference_ids(output_scope,claims,rows)
            assert any(key in quantities and row.get('claim_id')==claim['id'] and row.get('path')==[]
                and row['value']==2 for key,row in catalog.items())
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop);read=loop._publication_runtime
    if route=='registry' and case=='default_sort':
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        original_host=read.snapshot.as_dict();mechanical=deepcopy(original_host)
        assert freeze_host_snapshot(**mechanical).digest==read.snapshot.digest
        for fault in ('missing','boolean_count','extra','return_above_request'):
            broken=deepcopy(mechanical);target=next(row for row in broken['claims'] if row['id']==claim['id'])['target']
            if fault=='missing':target.pop('ranking_method')
            elif fault=='boolean_count':target['ranking_method']['source_rows']=True
            elif fault=='extra':target['ranking_method']['purpose']=marker
            else:target['ranking_method']['returned_rows']=3
            with pytest.raises(ContractError):freeze_host_snapshot(**broken)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json);content=[]
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==claim['id']]
    assert len(selected)==1
    if inline:
        slot,=[key for key,row in expand_answer_references(view).items() if row.get('kind')=='quantity'
            and row.get('claim_id')==claim['id'] and row.get('path')==[]]
        selected=[];content=[{'purpose':'interpretation','runs':[{'text':'The actual returned record count is '},
            {'ref':slot,'display':{'style':'raw','decimals':0}},{'text':'.'}]}]
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    if inline:reviewer.review_texts={'The actual returned record count is 2.'}
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('formal_ranking_method','submit_answer',{'products':selected,'content':content})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and marker not in body and private not in body
    from tests.support.rendered_text import visible_text
    assert 'sort_values' in visible_text(body) and ('请求前 '+str(n)+' 条记录' in body) is metadata
    assert ('部分排序方法详情未获' in body) is (case in {'hidden_sort','records_only'})
    answer=loop._accepted_answer
    actual=accepted_product_detail_paths(answer,'claim',claim['id']);prefix=['target','ranking_method']
    assert ([*prefix,'requested_n'] in actual) is metadata and ([*prefix,'source_rows'] in actual) is metadata
    assert ([*prefix,'sort_by'] in actual) is (metadata and case!='hidden_sort')
    assert all('parameters' not in member for member in actual)
    public=build_view(answer,'turn')[0]
    assert marker not in encode(public) and private not in encode(public)
    assert len(author.requests)==len(reviewer.audit_requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    if inline:
        from data_agent.agent.workbench_view import build_workbench_view
        from data_agent.agent.analysis_state import load_analysis_state
        for workbench in (build_workbench_view(loop.context.analysis_state),Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))):
            from tests.support.rendered_text import visible_text
            displayed=visible_text('\n'.join(row['summary'] for row in workbench['verified_conclusions']))
            assert 'sort_values' in displayed and marker not in displayed and marker not in encode(workbench)
    reply=next(row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert marker not in text and private not in text and ('请求前 '+str(n)+' 条记录' in text) is metadata
    assert path.read_bytes()==raw and len(author.requests)==len(reviewer.audit_requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['metadata_full','records_only','metadata_returned_only'])
def test_topn_observation_uses_metadata_and_original_source_range(engine,route,case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'when':pd.to_datetime([
        '2026-09-01T09:00:00','2026-09-01T10:00:00','2026-09-01T11:00:00']),'amount':[10,20,30]}))
    original='Deliver the true original-source and returned row diagnostic for this ranking, only where permitted. Its source count must not borrow the single returned record window.'
    root=native_operation_request(loop,original,['top_n'])
    args={'name':'orders','sort_by':'amount','n':1,'columns':'amount'}
    declaration={'kind':'table','scope':{'datasets':['orders'],'metrics':['amount'],'parameters':{
        'topn_sort_by':'amount','topn_ascending':False,'topn_n':1,'topn_columns':['amount'],'topn_output':'observation'}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    window=None if case=='records_only' else {'start_date':'2026-09-01T09:00:00',
        'end_date':'2026-09-01T11:00:00','filters':{'date_column':'when'}}
    if case=='metadata_returned_only':window['start_date']='2026-09-01T11:00:00'
    permission=scope(operations=('description',));permission['output_limits']=[{
        'source_ref':'orders','fields':None,'row_scope':window,
        'granularities':['records'] if case=='records_only' else ['metadata']}]
    author=authorize_existing_request(loop,permitted=['top_n'],business_scope=permission,
        proposed=[ToolCall('ranking_source_diagnostic','top_n',args)])
    rid,result=native_tool_receipt(loop,route,'top_n',args)
    assert result['records']==[{'amount':30}] and result['observation']=={'source_rows':3,'returned_rows':1}
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    observation,=[row for row in claims if row['basis_refs'][0]['result_path']==['observation']]
    assert observation['target']['output_scope']=={'fields':[],'granularity':'metadata','row_scope':None}
    if route!='registry':
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions
        rows=catalogue(claims,state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*publication_output_scope(loop),rows,claims,[],[])
        assert (observation['id'] not in excluded) is (case=='metadata_full')
        assert observation['value']=={'source_rows':3,'returned_rows':1}
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==observation['id']]
    allowed=case=='metadata_full';assert bool(selected) is allowed
    loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],review_original=original,
        review_proposals=[declaration],expected_result_available=allowed)
    response=Response(tool_calls=[ToolCall('formal_source_diagnostic','submit_answer',{'products':selected,'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and ('源表记录数' in body) is allowed
    answer=loop._accepted_answer
    assert next(row for row in answer['source_snapshot']['claims'] if row['id']==observation['id'])['value']=={'source_rows':3,'returned_rows':1}
    public=build_view(answer,'turn')[0]
    assert ('源表记录数' in public['body']) is allowed
    assert len(author.requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    assert len(author.requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('tool',['segmentation_analysis','cohort_analysis'])
@pytest.mark.parametrize('metadata',[True,False])
@pytest.mark.parametrize('diagnostic',[True,False])
def test_original_cluster_and_cohort_method_members_follow_the_actual_formal_product(engine,route,tool,metadata,diagnostic):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.contracts import ContractError,encode
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine;marker='PRIVATE_UNUSED_SOURCE_Alice'
    if tool=='segmentation_analysis':
        data=pd.DataFrame({'x':[0.,0.,10.,10.],'y':[1.,3.,11.,13.],'private':[marker]*4})
        args={'name':'orders','features':'x,y','n_clusters':2};key='segmentation_method';output='clusters'
        parameters={'segmentation_features':['x','y'],'segmentation_n_clusters':2,'segmentation_output':output}
        metrics=['x','y'];expected_n=4
    else:
        data=pd.DataFrame({'user':['A','B','A','C'],'when':pd.to_datetime(['2026-01-01','2026-01-02','2026-02-01','2026-02-02']),
            'event':['purchase']*4,'private':[marker]*4})
        args={'name':'orders','user_col':'user','time_col':'when','event_col':'event'};key='cohort_method';output='cohorts'
        parameters={'cohort_user_col':'user','cohort_time_col':'when','cohort_event_col':'event','cohort_output':output}
        metrics=[];expected_n=4
    if diagnostic:
        parameters['segmentation_output' if tool=='segmentation_analysis' else 'cohort_output']='observation'
        output='observation'
    persist_original_data(loop,'orders',data)
    original='Deliver the complete original method result, with only permitted actual method settings and observation details. Preserve original numbers, sample roles and unknown boundaries.'
    root=native_operation_request(loop,original,[tool])
    declaration={'kind':'table','scope':{'datasets':['orders'],'parameters':parameters}}
    if metrics:declaration['scope']['metrics']=metrics
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('description',))
    permission['output_limits']=[{'source_ref':'orders','fields':None,'row_scope':None,
        'granularities':['aggregate','metadata'] if metadata else ['aggregate']}]
    author=authorize_existing_request(loop,permitted=[tool],business_scope=permission,
        proposed=[ToolCall('original_cluster_or_cohort',tool,args)])
    rid,result=native_tool_receipt(loop,route,tool,args)
    assert result['observation']['source_rows']==result['observation']['effective_rows']==expected_n
    if tool=='segmentation_analysis':
        profiles=sorted(result['clusters'],key=lambda row:row['profile']['x']['mean'])
        assert [(row['size'],row['percentage'],row['profile']['x']['mean'],row['profile']['y']['mean']) for row in profiles]==[(2,50.,0.,2.),(2,50.,10.,12.)]
    else:
        assert result['cohorts']==[
            {'cohort':'2026-01','size':2,'retention':{'month_0':100.,'month_1':50.},'user_counts':{'month_0':2,'month_1':1}},
            {'cohort':'2026-02','size':1,'retention':{'month_0':100.,'month_1':None},'user_counts':{'month_0':1,'month_1':None}}]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    claim,=[row for row in claims if row['basis_refs'][0]['result_path']==[output]]
    assert claim['target'][key]['effective_rows']==4
    if route!='registry' and not (metadata and not diagnostic):
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[])
        assert (claim['id'] not in excluded) is (metadata or not diagnostic)
        paths=product_detail_paths(output_scope,claims,[])[claim['id']]
        assert (['target',key,'source_rows'] in paths) is metadata
        assert (['target',key,'effective_rows'] in paths) is metadata
        assert not any('parameters' in path for path in paths)
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop);read=loop._publication_runtime
    if route=='registry' and metadata:
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host=read.snapshot.as_dict();mechanical=deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest==read.snapshot.digest
        for fault in ('missing','boolean_count','extra','bad_method'):
            broken=deepcopy(mechanical);target=next(row for row in broken['claims'] if row['id']==claim['id'])['target']
            if fault=='missing':target.pop(key)
            elif fault=='boolean_count':target[key]['effective_rows']=True
            elif fault=='extra':target[key]['purpose']=marker
            elif tool=='segmentation_analysis':target[key]['random_state']=43
            else:target[key]['observed_dates']=['2026-02-02','2026-01-01']
            with pytest.raises(ContractError):freeze_host_snapshot(**broken)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    selected=[slot for slot,row in model_product_slots(json.loads(frame.view_json)).items() if row['kind']=='claim' and row['ref']==claim['id']]
    allowed=metadata or not diagnostic
    assert bool(selected) is allowed
    if diagnostic:assert claim['target']['output_scope']=={'fields':['x','y'] if tool=='segmentation_analysis' else ['user','when'],
        'granularity':'metadata','row_scope':None}
    loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],review_original=original,
        review_proposals=[declaration],expected_result_available=allowed)
    response=Response(tool_calls=[ToolCall('formal_cluster_or_cohort','submit_answer',{'products':selected,'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and marker not in body and ('部分方法详情未获' in body) is (not metadata and allowed)
    answer=loop._accepted_answer
    if diagnostic:
        assert next(row for row in answer['source_snapshot']['claims'] if row['id']==claim['id'])['value']==result['observation']
        assert any(row['kind']=='claim' and row.get('ref')==claim['id'] and row['disposition']=='accepted'
            for row in answer['render_trace']) is allowed
    paths=accepted_product_detail_paths(answer,'claim',claim['id'])
    assert (['target',key,'source_rows'] in paths) is metadata and (['target',key,'effective_rows'] in paths) is metadata
    assert not any('parameters' in p for p in paths)
    public=build_view(answer,'turn')[0]
    assert marker not in encode(public)
    assert len(author.requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    reply=next(row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert marker not in text and ('部分方法详情未获' in text) is (not metadata and allowed)
    assert path.read_bytes()==raw and len(author.requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('tool',['analyze_time_series','attribution_analysis'])
@pytest.mark.parametrize('member',['result','diagnostic','restricted_detail'])
@pytest.mark.parametrize('metadata',[True,False])
def test_actual_time_series_and_factor_method_roles_preserve_results_without_private_scope_dump(engine,route,tool,member,metadata):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.contracts import ContractError,encode
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel,expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine;private_time='PRIVATE_TIME_FIELD_Alice';private_unit='PRIVATE_UNIT_FIELD_Alice';marker='PRIVATE_UNUSED_RECORD_Bob'
    if tool=='analyze_time_series':
        data=pd.DataFrame({private_time:pd.date_range('2026-01-01',periods=3),'amount':[10.,20.,30.],'unused':[marker]*3})
        args={'name':'orders'};output={'result':'statistics','diagnostic':'observation','restricted_detail':'date_range'}[member]
        parameters={'time_series_date_col':private_time,'time_series_value_col':'amount','time_series_output':output}
        key='time_series_method';expected_n=3
    else:
        data=pd.DataFrame({'amount':[1.,4.,2.,5.,4.,8.,6.,9.],'x':list(range(8)),'z':[0.,2.,1.,3.,2.,4.,3.,5.],
            private_unit:['u'+str(i//2) for i in range(8)],private_time:pd.date_range('2026-01-01',periods=8),'unused':[marker]*8})
        args={'name':'orders','target_col':'amount','features':'x,z','unit_col':private_unit,'time_col':private_time}
        output={'result':'effective_n','diagnostic':'observation','restricted_detail':'time_observation'}[member]
        parameters={'factor_features':['x','z'],'factor_unit_col':private_unit,'factor_time_col':private_time,'factor_output':output}
        key='attribution_method';expected_n=8
    persist_original_data(loop,'orders',data)
    original='Deliver the requested actual native result and permitted method details. Private auxiliary field names must not become public merely because they were read, and source diagnostics need their own scope.'
    root=native_operation_request(loop,original,[tool]);inline=tool=='attribution_analysis' and member=='result'
    declaration={'kind':'measurement' if inline else 'table','scope':{'datasets':['orders'],'metrics':['amount'],
        'parameters':parameters,**({'quantity':'count'} if inline else {})}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    fields=None if member=='diagnostic' else ['amount'] if tool=='analyze_time_series' else ['amount','x','z']
    permission=scope(operations=('description',) if tool=='analyze_time_series' else ('inference',))
    permission['output_limits']=[{'source_ref':'orders','fields':fields,'row_scope':None,
        'granularities':['aggregate','metadata'] if metadata else ['aggregate']}]
    author=authorize_existing_request(loop,permitted=[tool],business_scope=permission,
        proposed=[ToolCall('original_time_or_factor',''+tool,args)])
    rid,result=native_tool_receipt(loop,route,tool,args)
    assert result['observation']['source_rows']==result['observation']['effective_rows']==expected_n
    if tool=='analyze_time_series':
        assert result['statistics']=={'mean':20.,'std':8.165,'min':10.,'max':30.}
        assert result['trend']['slope']==10. and result['trend']['axis']=='sorted_observation_index'
    else:assert result['effective_n']==8 and result['unit_observation']['used_for_grouping'] is False and result['time_observation']['used_for_correlation_correction'] is False
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    claim,=[row for row in claims if row['basis_refs'][0]['result_path']==[output]]
    assert claim['target'][key]['source_rows']==expected_n
    allowed=member=='result' or member=='diagnostic' and metadata
    if route!='registry' and not (member=='result' and metadata):
        # All original route/method inputs still execute. Shared disclosure
        # combinations use their owner directly; Registry below retains the
        # formal answer, review, public projection and cold/export witnesses
        # for every original tool/member/metadata combination.
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths,quantity_reference_ids
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[])
        assert (claim['id'] not in excluded) is allowed
        paths=product_detail_paths(output_scope,claims,[])[claim['id']]
        assert (['target',key,'source_rows'] in paths) is metadata
        if member=='result':
            assert ['target',key,'date_col' if tool=='analyze_time_series' else 'time_col'] not in paths
        if inline:
            from data_agent.agent.publication.answer_references import build_reference_catalog
            catalog=build_reference_catalog(claims)
            quantities=quantity_reference_ids(output_scope,claims,rows)
            assert any(ref in quantities and row['kind']=='quantity' and row.get('claim_id')==claim['id']
                and row.get('path')==[] and row['value']==8 for ref,row in catalog.items())
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop);read=loop._publication_runtime
    if route=='registry' and metadata and member=='diagnostic':
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host=read.snapshot.as_dict();mechanical=deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest==read.snapshot.digest
        for fault in ('missing','boolean_count','extra','bad_role'):
            broken=deepcopy(mechanical);target=next(row for row in broken['claims'] if row['id']==claim['id'])['target']
            if fault=='missing':target.pop(key)
            elif fault=='boolean_count':target[key]['source_rows']=True
            elif fault=='extra':target[key]['purpose']=marker
            elif tool=='analyze_time_series':target[key]['date_range']['start']='not-a-date'
            else:target[key]['filter_fields']=[]
            with pytest.raises(ContractError):freeze_host_snapshot(**broken)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==claim['id']]
    assert bool(selected) is allowed;content=[]
    if inline:
        slot,=[slot for slot,row in expand_answer_references(view).items() if row.get('kind')=='quantity'
            and row.get('claim_id')==claim['id'] and row.get('path')==[]]
        selected=[];content=[{'purpose':'interpretation','runs':[{'text':'The actual finite sample count is '},
            {'ref':slot,'display':{'style':'raw','decimals':0}},{'text':'.'}]}]
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,
        review_proposals=[declaration],expected_result_available=allowed)
    if inline:reviewer.review_texts={'The actual finite sample count is 8.'}
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('formal_time_or_factor','submit_answer',{'products':selected,'content':content})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and marker not in body
    if member!='diagnostic':assert private_time not in body and private_unit not in body
    assert ('部分方法详情未获' in body) is (allowed and member=='result')
    answer=loop._accepted_answer
    assert next(row for row in answer['source_snapshot']['claims'] if row['id']==claim['id'])['value']==result[output]
    actual=accepted_product_detail_paths(answer,'claim',claim['id'])
    assert (['target',key,'source_rows'] in actual) is (allowed and metadata)
    if member=='result':assert ['target',key,'date_col' if tool=='analyze_time_series' else 'time_col'] not in actual
    public=build_view(answer,'turn')[0]
    assert marker not in encode(public)
    assert len(author.requests)==len(reviewer.audit_requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    reply=next(row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert marker not in text
        if member!='diagnostic':assert private_time not in text and private_unit not in text
    assert path.read_bytes()==raw and len(author.requests)==len(reviewer.audit_requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['events','sets','aggregate','inferred','rates','rates_table'])
@pytest.mark.parametrize('metadata',[True,False])
def test_funnel_actual_branch_and_original_operands_follow_formal_member(engine,route,case,metadata):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.contracts import ContractError,encode
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel,expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine;marker='PRIVATE_UNUSED_FUNNEL_ARGS_Alice'
    args={'name':'orders'}
    if case in {'events','sets'}:
        data=pd.DataFrame({'uid':['u1','u1','u2','u2'],'event':['A','B','A','B'],
            'when':pd.to_datetime(['2026-09-01T09:00:00','2026-09-01T10:00:00','2026-09-01T09:00:00','2026-09-01T12:00:00'])})
        args.update(mode='steps',user_col='uid',event_col='event',steps='A,B')
        if case=='events':args.update(time_col='when',window_hours=1)
        expected=.5 if case=='events' else 1.;operands={'numerator':1 if case=='events' else 2,'denominator':2}
    elif case in {'aggregate','inferred'}:
        data=pd.DataFrame({'stage':['A','B'],'count':[20,5]})
        args.update(mode='aggregate',step_col='stage',count_col='count',user_col=marker,steps='A,B' if case=='aggregate' else '')
        expected=.25;operands={'numerator':5,'denominator':20}
    else:
        data=pd.DataFrame({'A':[.5],'B':[.33335]})
        args.update(mode='rates',rate_cols='A,B',user_col=marker)
        expected=.6667;operands={'numerator':.33335,'denominator':.5}
    persist_original_data(loop,'orders',data)
    original='Deliver the original funnel result with permitted exact method and numerator/denominator details. Preserve the actual event/set/count/rate unit; do not publish ignored arguments or reconstruct operands from rounded displays.'
    root=native_operation_request(loop,original,['funnel_analysis']);table=case=='rates_table'
    declaration={'kind':'table' if table else 'measurement','scope':{'datasets':['orders'],
        'parameters':{'funnel_mode':args['mode'],'funnel_output':'steps' if table else 'overall_conversion'},
        **({} if table else {'quantity':'value'})}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('description',));permission['output_limits']=[{
        'source_ref':'orders','fields':None,'row_scope':None,'granularities':['aggregate','metadata'] if metadata else ['aggregate']}]
    author=authorize_existing_request(loop,permitted=['funnel_analysis'],business_scope=permission,
        proposed=[ToolCall('original_funnel_branch','funnel_analysis',args)])
    rid,result=native_tool_receipt(loop,route,'funnel_analysis',args)
    assert result['overall_conversion']==expected and result['overall_operands']==operands
    assert [row['step'] for row in result['steps']]==['A','B']
    if case=='rates_table':assert result['steps'][1]['cumulative_rate']==.3334 and result['overall_operands']['numerator']==.33335
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    claim,=[row for row in claims if row['basis_refs'][0]['result_path']==(['steps'] if table else ['overall_conversion'])]
    method=claim['target']['funnel_method'];assert method['overall_operands']==operands and marker not in encode(method)
    assert method['temporal_order_verified'] is (case=='events')
    assert method['step_order']==('inferred_from_aggregate_counts' if case=='inferred' else 'explicit')
    if route!='registry' and not (case=='events' and metadata):
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths,quantity_reference_ids
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        excluded=disclosure_exclusions(*output_scope,rows,claims,[],[])
        assert (claim['id'] not in excluded) is (metadata or not table)
        paths=product_detail_paths(output_scope,claims,[])[claim['id']];base=['target','funnel_method']
        assert [*base,'overall_operands','denominator'] in paths
        config_key='user_col' if case in {'events','sets'} else 'count_col' if case in {'aggregate','inferred'} else 'rate_cols'
        config_path=[*base,'configuration',config_key]+([0] if config_key=='rate_cols' else [])
        assert (config_path in paths) is metadata
        if not table:
            from data_agent.agent.publication.answer_references import build_reference_catalog
            catalog=build_reference_catalog(claims);quantities=quantity_reference_ids(output_scope,claims,rows)
            assert any(ref in quantities and row['kind']=='quantity' and row.get('claim_id')==claim['id']
                and row.get('path')==[] and row['value']==expected for ref,row in catalog.items())
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop);read=loop._publication_runtime
    if route=='registry' and metadata:
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host=read.snapshot.as_dict();mechanical=deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest==read.snapshot.digest
        for fault in ('missing','boolean_operand','extra','wrong_temporal'):
            broken=deepcopy(mechanical);target=next(row for row in broken['claims'] if row['id']==claim['id'])['target']
            if fault=='missing':target.pop('funnel_method')
            elif fault=='boolean_operand':target['funnel_method']['overall_operands']['denominator']=True
            elif fault=='extra':target['funnel_method']['configuration']['unused_note']=marker
            else:target['funnel_method']['temporal_order_verified']=not method['temporal_order_verified']
            with pytest.raises(ContractError):freeze_host_snapshot(**broken)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==claim['id']]
    allowed=metadata or not table;assert bool(selected) is allowed;content=[]
    statement='The actual overall ratio is '+format(expected,'.4f')+'.'
    if not table:
        slot,=[slot for slot,row in expand_answer_references(view).items() if row.get('kind')=='quantity'
            and row.get('claim_id')==claim['id'] and row.get('path')==[]]
        selected=[];content=[{'purpose':'interpretation','runs':[{'text':'The actual overall ratio is '},
            {'ref':slot,'display':{'style':'raw','decimals':4}},{'text':'.'}]}]
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration],expected_result_available=allowed)
    if not table:reviewer.review_texts={statement}
    loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('formal_funnel_method','submit_answer',{'products':selected,'content':content})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and marker not in body and ('部分方法详情未获' in body) is (allowed and not metadata)
    if not table:assert statement in body
    answer=loop._accepted_answer
    actual=accepted_product_detail_paths(answer,'claim',claim['id']);base=['target','funnel_method']
    assert ([*base,'overall_operands','denominator'] in actual) is allowed
    config_key='user_col' if case in {'events','sets'} else 'count_col' if case in {'aggregate','inferred'} else 'rate_cols'
    config_path=[*base,'configuration',config_key]+([0] if config_key=='rate_cols' else [])
    assert (config_path in actual) is (allowed and metadata)
    if not table:assert next(row for row in answer['source_snapshot']['claims'] if row['id']==claim['id'])['value']==expected
    public=build_view(answer,'turn')[0]
    assert marker not in encode(public)
    assert len(author.requests)==len(reviewer.audit_requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    reply=next(row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert marker not in text and ('部分方法详情未获' in text) is (allowed and not metadata)
    assert path.read_bytes()==raw and len(author.requests)==len(reviewer.audit_requests)==1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('fields_allowed',[True,False])
@pytest.mark.parametrize('metadata',[True,False])
@pytest.mark.parametrize('unit_column',['PRIVATE_UNIT_FIELD_Alice','row'])
def test_ab_original_group_order_and_unit_footer_follow_actual_output_roles(engine,monkeypatch,route,fields_allowed,metadata,unit_column):
    import json
    import pandas as pd
    from contextvars import Context
    from copy import deepcopy
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime,native
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.contracts import ContractError,encode
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel,expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=engine;first='PRIVATE_GROUP_B_Alice';second='PRIVATE_GROUP_A_Alice'
    persist_original_data(loop,'orders',pd.DataFrame({'bucket':[first]*4+[second]*4,
        'amount':[10.,10.,11.,11.,2.,2.,3.,3.],unit_column:['b1','b1','b2','b2','a1','a1','a2','a2']}))
    args={'name':'orders','group_col':'bucket','metric_col':'amount','method':'ttest','unit_col':unit_column,'unit_aggregation':'sum'}
    original='Report the exact second-minus-first unit-aggregated difference and only permitted method information. Keep private unit and group identities out unless permitted; source group order must survive canonical JSON.'
    root=native_operation_request(loop,original,['ab_test'])
    declaration={'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'difference',
        'parameters':{'ab_method':'ttest','ab_output':'difference'}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(operations=('inference',));permission['output_limits']=[{
        'source_ref':'orders','fields':None if fields_allowed else ['amount'],'row_scope':None,
        'granularities':['aggregate','metadata'] if metadata else ['aggregate']}]
    author=authorize_existing_request(loop,permitted=['ab_test'],business_scope=permission,
        proposed=[ToolCall('actual_ab_order','ab_test',args)])
    rid,result=native_tool_receipt(loop,route,'ab_test',args)
    assert result['group_order']==[first,second] and result['difference']['absolute']==-16.
    assert result['groups'][first]['mean']==21. and result['groups'][second]['mean']==5.
    assert result['groups'][first]['n']==result['groups'][second]['n']==2 and result['unit_aggregation']=='sum'
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    loader=native.load_receipt_result
    def canonicalized(**kwargs):
        context,record,payload,binding=loader(**kwargs)
        return context,record,json.loads(json.dumps(payload,sort_keys=True)),binding
    with monkeypatch.context() as patch:
        patch.setattr(native,'load_receipt_result',canonicalized)
        canonical_claims,_=native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)
    canonical=next(row for row in canonical_claims if row['basis_refs'][0]['result_path']==['difference','absolute'])
    assert canonical['value']==-16. and canonical['target']['ab_method']['group_order']==[first,second]
    claims,_=read_products(loop.context.analysis_state,receipt)
    claim,=[row for row in claims if row['basis_refs'][0]['result_path']==['difference','absolute']]
    if route!='registry' and not (fields_allowed and metadata and unit_column=='PRIVATE_UNIT_FIELD_Alice'):
        from data_agent.agent.execution_authorization import publication_output_scope
        from data_agent.agent.publication.deliveries import catalogue
        from data_agent.agent.publication.presentation_scope import disclosure_exclusions,product_detail_paths,quantity_reference_ids
        from data_agent.agent.publication.answer_references import build_reference_catalog
        output_scope=publication_output_scope(loop)
        rows=catalogue(claims,state=loop.context.analysis_state)
        assert claim['id'] not in disclosure_exclusions(*output_scope,rows,claims,[],[])
        paths=product_detail_paths(output_scope,claims,[])[claim['id']];base=['target','ab_method']
        assert all([*base,key] in paths for key in ('method','design','unit_aggregation'))
        assert ([*base,'analysis_unit'] in paths) is (metadata and fields_allowed)
        assert ([*base,'group_order',0] in paths) is fields_allowed
        catalog=build_reference_catalog(claims)
        quantities=quantity_reference_ids(output_scope,claims,rows)
        assert any(key in quantities and row.get('claim_id')==claim['id'] and row.get('path')==[]
            and row['value']==-16 for key,row in catalog.items())
        assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers
        return
    runtime.publication_prompt(loop);read=loop._publication_runtime
    if route=='registry' and fields_allowed and metadata:
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        host=read.snapshot.as_dict();mechanical=deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest==read.snapshot.digest
        for fault in ('missing','extra','bad_order','wrong_owner','bad_tool'):
            broken=deepcopy(mechanical);target=next(row for row in broken['claims'] if row['id']==claim['id'])['target']
            if fault=='missing':target.pop('ab_method')
            elif fault=='extra':target['ab_method']['raw_note']='PRIVATE_UNUSED_Alice'
            elif fault=='bad_order':target['ab_method']['group_order']=[first,first]
            elif fault=='bad_tool':target['tool']=[]
            else:target['ranking_method']={}
            with pytest.raises(ContractError):freeze_host_snapshot(**broken)
        def wrong_order(**kwargs):
            context,record,payload,binding=loader(**kwargs)
            payload=deepcopy(payload);payload['group_order'].reverse()
            return context,record,payload,binding
        with monkeypatch.context() as patch:
            patch.setattr(native,'load_receipt_result',wrong_order)
            with pytest.raises(ContractError) as refused:native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)
            assert refused.value.code=='result_contract_mismatch'
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    slot,=[slot for slot,row in expand_answer_references(json.loads(frame.view_json)).items() if row.get('kind')=='quantity'
        and row.get('claim_id')==claim['id'] and row.get('path')==[]]
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    reviewer.review_texts={'The exact second-minus-first difference is -16.'};loop.auxiliary_llm_client=reviewer
    response=Response(tool_calls=[ToolCall('formal_ab_difference','submit_answer',{'products':[],'content':[{
        'purpose':'interpretation','runs':[{'text':'The exact second-minus-first difference is '},
            {'ref':slot,'display':{'style':'raw','decimals':0}},{'text':'.'}]}]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and 'The exact second-minus-first difference is -16.' in body
    from tests.support.rendered_text import visible_text
    displayed=visible_text(body)
    assert (first in displayed and second in displayed) is fields_allowed
    if unit_column!='row':assert (unit_column in displayed) is (metadata and fields_allowed)
    assert ('部分组身份／单位字段详情未获' in body) is (not fields_allowed or not metadata)
    answer=loop._accepted_answer
    paths=accepted_product_detail_paths(answer,'claim',claim['id']);base=['target','ab_method']
    assert [*base,'method'] in paths and [*base,'design'] in paths and [*base,'unit_aggregation'] in paths
    assert ([*base,'analysis_unit'] in paths) is (metadata and fields_allowed)
    assert ([*base,'group_order',0] in paths) is fields_allowed
    public=build_view(answer,'turn')[0]
    if not fields_allowed:assert first not in encode(public) and second not in encode(public)
    if unit_column!='row':
        assert (unit_column in visible_text(public['body'])) is (metadata and fields_allowed)
        if not (metadata and fields_allowed):assert unit_column not in encode(public)
    assert len(author.requests)==len(reviewer.audit_requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    reply=next(row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt)
        assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        displayed=visible_text(text,html=fmt=='html')
        assert (first in displayed and second in displayed) is fields_allowed
        if unit_column!='row':assert (unit_column in displayed) is (metadata and fields_allowed)
    assert path.read_bytes()==raw and len(author.requests)==len(reviewer.audit_requests)==1


@pytest.mark.parametrize('route,mode',[(route,'product') for route in ('registry','direct','automatic')]
    + [('registry',mode) for mode in ('inline','field_denied','metadata_only','window_denied')])
def test_group_source_calendar_days_keeps_its_own_field_endpoints_and_same_answer_details(engine,route,mode):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.contracts import encode,ContractError
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel,expand_answer_references
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'group':['A']*3,'amount':[10,20,30],
        'when':pd.to_datetime(['2026-09-01','2026-09-03','2026-09-05']),
        'PRIVATE_DATE_Alice':pd.date_range('2030-01-01',periods=3)}))
    original='Group the original source and deliver only the inclusive observed calendar span for when, with its exact endpoints. Keep the other date column private. If disclosure excludes this result, state the missing delivery without changing the computation.'
    root=native_operation_request(loop,original,['transform_data'])
    declaration={'kind':'measurement','scope':{'datasets':['orders'],'metrics':['when'],'quantity':'calendar_days',
        'parameters':{'transform_operation':'group_aggregate','transform_output':'source_observation'}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    args={'name':'orders','operation':'group_aggregate','group_by':['group'],
        'aggregations':[{'column':'amount','functions':['sum','count']}],'save_as':'actual_child'}
    permission=scope(operations=('transformation',));permission['sources'][0]['allow_derived']=True
    permission['output_limits']=[{'source_ref':'orders','fields':['amount','group'] if mode=='field_denied' else ['when'],
        'row_scope':{'start_date':'2026-09-01','end_date':'2026-09-03','filters':{'date_column':'when'}} if mode=='window_denied' else None,
        'granularities':['metadata'] if mode=='metadata_only' else ['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('original_group','transform_data',args)])
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    assert rid and result['rows']==1 and result['measurement_records']==[{'group':'A','amount_sum':60,'amount_count':3}]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    days,=[row for row in claims if row['basis_refs'][0]['result_path']==['source_observation','observation_window','columns','when']]
    assert days['value']==5 and days['target']['output_scope']['fields']==['when']
    assert set(days['target']['observed_date_columns']['columns'])=={'when'}
    assert days['derivation']['operand_paths']==[['source_observation','observation_window','columns','when',key] for key in ('min','max')]
    whole=next(row for row in claims if row['basis_refs'][0]['result_path']==['source_observation'])
    assert whole['target']['output_scope']=={'fields':['when','PRIVATE_DATE_Alice'],'granularity':'metadata','row_scope':None}
    from data_agent.agent.publication.products import tool_display_projection
    progress=tool_display_projection(loop.context,receipt,{'summary':encode(result),'data':result})
    assert 'PRIVATE_DATE_Alice' not in encode(progress) and '2030-' not in encode(progress)
    runtime.publication_prompt(loop);read=loop._publication_runtime
    mechanical=read.snapshot.as_dict()
    assert freeze_host_snapshot(**mechanical).digest==read.snapshot.digest
    if mode=='product' and route=='registry':
        broken=deepcopy(mechanical);target=next(row['target'] for row in broken['claims'] if row['id']==days['id'])
        target['observed_date_columns']['columns']['wrong_column']=target['observed_date_columns']['columns'].pop('when')
        with pytest.raises(ContractError):freeze_host_snapshot(**broken)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json)
    selected=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim' and row['ref']==days['id']]
    assert whole['id'] not in {row['ref'] for row in model_product_slots(view).values()}
    allowed=mode in {'product','inline'};assert bool(selected)==allowed
    reviewer=_NativeProductModel('',None,None,None,[],review_original=original,review_proposals=[declaration])
    loop.auxiliary_llm_client=reviewer;content=[]
    if mode=='inline':
        slot,=[key for key,row in expand_answer_references(view).items() if row['kind']=='quantity' and row.get('claim_id')==days['id'] and row['path']==[]]
        reviewer.review_texts={'Observed inclusive days: 5.'};selected=[]
        content=[{'purpose':'interpretation','runs':[{'text':'Observed inclusive days: '},{'ref':slot,'decimals':0},{'text':'.'}]}]
    response=Response(tool_calls=[ToolCall('publish_original_days','submit_answer',{'products':selected,'content':content})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and 'PRIVATE_DATE_Alice' not in body and '2030-' not in body
    if allowed:assert has_numeric_literal(body,5) and '2026-09-01' in body and '2026-09-05' in body and '采集截止' in body
    else:
        assert not has_numeric_literal(body,5) and '2026-09-05' not in body
        assert any(row['status']!='answered' for row in loop._accepted_answer['requirement_outcomes'])
    assert len(author.requests)==1 and len(reviewer.audit_requests)<=1
    answer=loop._accepted_answer
    paths=accepted_product_detail_paths(answer,'claim',days['id'])
    assert (['target','observed_date_columns','columns','when'] in paths)==allowed
    assert not any('PRIVATE_DATE_Alice' in path for path in paths)
    public,_=build_view(answer,'turn');assert public['body']==body
    if route!='registry':
        return  # Every original branch retains its real producer/formal AA; Registry owns repeated persistence.
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    file=cfg.sessions_resolved/loop.session_id/reference['path'];raw=file.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    warm=build_workbench_view(loop.context.analysis_state);cold=Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id)))
    if allowed:assert '2026-09-05' in encode(warm) and '2026-09-05' in encode(cold)
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt);assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert ('2026-09-05' in text)==allowed and 'PRIVATE_DATE_Alice' not in text and '2030-' not in text
    assert file.read_bytes()==raw


@pytest.mark.parametrize('operation,route,gap',[(operation,'registry',gap)
    for operation in ('select','rename','sort','filter','group_aggregate','resample','merge','pivot','melt') for gap in (False,True)]
    + [('filter',route,gap) for route in ('direct','automatic') for gap in (False,True)])
def test_derived_curve_members_bind_native_parent_positions_and_original_clock(engine,monkeypatch,operation,route,gap):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.products import read_products,collect_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view,accepted_product_detail_paths
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.tools import curve_fitting as curve_owner
    from tests.support.publication_runtime import native_operation_request,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.publication_inputs import read_original_frame
    from tests.support.rendered_text import has_numeric_literal
    loop,cfg=engine;values=[10,20,40,80,160]
    stamps=[pd.Timestamp('2026-09-10T09:00:00+08:00')+pd.Timedelta(days=i) for i in range(5)]
    original=pd.DataFrame([{'when':stamp if inside else pd.Timestamp('2026-08-01T11:00:00+08:00'),
        'age':i+1,'value':value if inside else value*2,'people':1,'through':5 if inside else 0,'series':'original'}
        for i,(stamp,value) in enumerate(zip(stamps,values)) for inside in (True,False)],index=[i//2 for i in range(10)])
    persist_original_data(loop,'parent',original)
    names=('parent','merge_aux') if operation=='merge' else ('parent',)
    if operation=='merge':persist_original_data(loop,'merge_aux',pd.DataFrame({'age':range(1,6),'flag':['same']*5}))
    transform={'name':'parent','operation':operation,'save_as':'child'}
    curve={'name':'child','x_col':'age','y_col':'value','weight_col':'people','mature_through_col':'through','zero_values':'keep'}
    if operation=='select':transform['columns']=list(original.columns)
    elif operation=='sort':transform.update(sort_by=['age'],ascending=False)
    elif operation=='rename':
        transform['rename_mapping']={'when':'child_clock','age':'coordinate','value':'metric','people':'weights','through':'mature'}
        curve.update(x_col='coordinate',y_col='metric',weight_col='weights',mature_through_col='mature')
    elif operation=='filter':transform['condition']='through >= 5'
    elif operation=='group_aggregate':
        transform.update(group_by=['when','age'],aggregations=[{'column':'value','functions':['sum']},
            {'column':'people','functions':['sum']},{'column':'through','functions':['max']}])
        curve.update(y_col='value_sum',weight_col='people_sum',mature_through_col='through_max')
    elif operation=='resample':
        transform.update(date_col='when',freq='D',resample_agg={'age':'max','value':'sum','people':'sum','through':'max'})
    elif operation=='merge':transform.update(other_name='merge_aux',merge_on='age',merge_how='inner')
    elif operation=='pivot':
        transform['params']=encode({'index':['when','age','people','through'],'columns':'series','values':'value'})
        curve['y_col']='original'
    else:
        transform.update(operation='pivot',melt_id_vars=['when','age','people','through'],melt_value_vars=['value'],
            params=encode({'value_name':'melted_value'}))
        curve['y_col']='melted_value'
    original_question='Create the native child and fit its original weighted mature curve. Publish only the permitted middle value, retain an independent last value if the middle is excluded, and keep the actual original source date scope. Do not publish other curve members.'
    root=native_operation_request(loop,original_question,['transform_data','curve_fitting','create_chart'])
    declaration={'kind':'measurement','scope':{'datasets':['child'],'metrics':[curve['y_col']],'quantity':'value',
        'parameters':{'zero_values':'keep','curve_weight_col':curve['weight_col'],'curve_mature_through_col':curve['mature_through_col']}}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=names,operations=('transformation','description','chart'))
    for source in permission['sources']:source['allow_derived']=True
    window=({'period_a':'2026-09-10T09:00:00+08:00~2026-09-11T10:00:00+08:00',
        'period_b':'2026-09-13T09:00:00+08:00~2026-09-14T10:00:00+08:00','filters':{'date_column':'when'}} if gap else
        {'start_date':'2026-09-10T09:00:00+08:00','end_date':'2026-09-14T10:00:00+08:00','filters':{'date_column':'when'}})
    permission['output_limits']=[{'source_ref':'parent','fields':None,'row_scope':window,'granularities':['aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['transform_data','curve_fitting','create_chart'],business_scope=permission,
        proposed=[ToolCall('real_native_child','transform_data',transform)])
    transform_id,transformed=native_tool_receipt(loop,route,'transform_data',transform)
    assert transform_id and transformed['dataset']=='child'
    fits=[];fit=curve_owner._fit
    def observed_fit(x,y,family):fits.append(family);return fit(x,y,family)
    monkeypatch.setattr(curve_owner,'_fit',observed_fit)
    rid,result=native_tool_receipt(loop,route,'curve_fitting',curve)
    assert rid and result['effective_n']==5 and [row['y'] for row in result['points']]==values and len(fits)==3
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    identity=receipt['data_identities']['child']
    assert loop.context.workspace._publication_records_within('parent',
        next(row for row in loop.context.analysis_state.tool_receipts if row['id']==transform_id)['operation_binding']['source_data_identities']['parent'],window) is not True
    child=read_original_frame(loop,'child')
    if operation=='rename':assert 'when' not in child and 'child_clock' in child
    if operation=='resample':assert all(value.hour==0 for value in child['when'])
    claims,_=read_products(loop.context.analysis_state,receipt)
    middle,=[row for row in claims if row['basis_refs'][0]['result_path']==['points',2,'y']]
    last,=[row for row in claims if row['basis_refs'][0]['result_path']==['points',4,'y']]
    if operation=='rename' and not gap:
        from data_agent.session.workspace import Workspace
        from data_agent.agent.publication.presentation_scope import product_detail_paths
        fingerprint=Workspace._frame_fingerprint;scans=[]
        def observed_fingerprint(frame):
            import traceback
            scans.append(tuple((row.name,row.lineno) for row in traceback.extract_stack(limit=5)[:-1]))
            return fingerprint(frame)
        with monkeypatch.context() as scan_probe:
            scan_probe.setattr(Workspace,'_frame_fingerprint',staticmethod(observed_fingerprint))
            product_detail_paths(receipt_output_scope(loop.context,receipt),claims,[])
        from collections import Counter
        assert 0<len(scans)<=12,Counter(scans)  # child plus exact parent, not per point/field
        (cfg.sessions_resolved.parent/'derived-fingerprint-counts.json').write_text(json.dumps({'full_frame_scans':len(scans),'sources':2,'point_count':len(result['points']),'stacks':str(Counter(scans))}),encoding='utf-8')
    if operation in {'resample','rename'}:
        from plotly.graph_objects import Figure
        def unavailable(self,**kwargs):raise RuntimeError('Fixed image renderer unavailable; preserve original interactive arrays.')
        monkeypatch.setattr(Figure,'to_image',unavailable)
        chart_id,chart=native_tool_receipt(loop,'registry','create_chart',
            {'chart_type':'line','result_ref':receipt['detail_ref']['path'],'x_col':'x','y_col':'actual',
             'purpose':'exploratory','title':'Original native derived curve'},result_kind='tool')
        assert chart_id and not chart.is_error
        _,graphs,_,_,_,descriptions,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={chart_id},_with_rows=True)
        graph,=graphs;chart_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==chart_id)
        excluded=disclosure_exclusions(*receipt_output_scope(loop.context,chart_receipt),descriptions,[],graphs,[])
        assert (graph['id'] not in excluded)==(not gap) and len(fits)==3
        assert graph['target']['chart_binding']['output_scope']['row_scope'] is None
    runtime.publication_prompt(loop);read=loop._publication_runtime
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    view=json.loads(frame.view_json);slots={row['ref']:slot for slot,row in model_product_slots(view).items() if row['kind']=='claim'}
    assert (middle['id'] in slots)==(not gap) and last['id'] in slots
    selected=last if gap else middle
    review=_NativeProductModel('',None,None,None,[],expected_result_available=not gap,review_original=original_question,review_proposals=[declaration]);loop.auxiliary_llm_client=review
    response=Response(tool_calls=[ToolCall('native_parent_member','submit_answer',{'products':[slots[selected['id']]],'content':[]})]);response.request_frame=frame
    body,error=runtime.publish(loop,prepare_terminal_draft(loop,response))
    assert error is None and has_numeric_literal(body,160 if gap else 40) and len(fits)==3
    assert len(author.requests)==1 and len(review.audit_requests)<=1
    if gap:assert any(row['status']!='answered' for row in loop._accepted_answer['requirement_outcomes'])
    answer=loop._accepted_answer
    public,_=build_view(answer,'turn')
    assert len(fits)==3
    assert public['body']==body
    assert accepted_product_detail_paths(answer,'claim',selected['id'])
    if route!='registry':
        return  # Registry covers every original disclosure/method branch and its repeated cold/export consumers.
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1];file=cfg.sessions_resolved/loop.session_id/reference['path'];raw=file.read_bytes()
    assert read_answer(loop.session_id,reference)==answer
    assert public['body']==body and Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    assert accepted_product_detail_paths(answer,'claim',selected['id'])
    assert selected['id'] in encode(build_workbench_view(loop.context.analysis_state))
    assert selected['id'] in encode(Context().run(lambda:build_workbench_view(load_analysis_state(loop.session_id))))
    if operation=='rename' and not gap:
        # Actual ancestor bytes changing cannot reuse a previously true batch.
        from tests.support.source_units import changed_original_data
        current=receipt_output_scope(loop.context,receipt)
        changed=read_original_frame(loop,'parent').copy();changed.iloc[0,changed.columns.get_loc('when')]=pd.Timestamp('2020-01-01T00:00:00+08:00')
        rows=[{'id':middle['id'],'kind':'measurement','claim_ids':[middle['id']],'artifact_ids':[],
            'effect_ids':[],'data_identities':{},'metrics':[],'parameters':{}}]
        checks={}
        assert middle['id'] not in disclosure_exclusions(*current,rows,[middle],[],[],row_checks=checks)
        with changed_original_data(loop,'parent',changed):
            assert middle['id'] in disclosure_exclusions(*current,rows,[middle],[],[],row_checks=checks)
    saved=load_session(loop.session_id);reply=next(row for row in saved['messages'] if row.get('answer_ref')==reference)
    for fmt in ('markdown','html'):
        exported=export_assistant_reply(loop.session_id,reply_id=reply['reply_id'],format=fmt);assert exported['status']=='exported'
        text=(cfg.sessions_resolved.parent/exported['artifact_path']).read_text(encoding='utf-8')
        assert has_numeric_literal(text,160 if gap else 40,html=(fmt=='html'))
    assert file.read_bytes()==raw and len(fits)==3


@pytest.mark.parametrize('consumer',['forecast','synthesize_time_series','run_python','create_chart'])
@pytest.mark.parametrize('operation',['filter','rename','resample'])
@pytest.mark.parametrize('gap',[False,True])
def test_native_derived_publication_readers_keep_parent_instants_and_future_coordinates(engine,monkeypatch,consumer,operation,gap):
    import json
    import numpy as np
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.products import read_products,collect_products
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.turns import RequestFrame
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    loop,_=engine
    dates=pd.date_range('2026-09-01T09:00:00',periods=30)
    parent=pd.DataFrame({'when':[pd.Timestamp('2026-08-01T09:00:00'),*dates],'amount':[999,*range(1,31)]},index=[0]*31)
    persist_original_data(loop,'parent',parent)
    if consumer=='synthesize_time_series':
        persist_original_data(loop,'other',pd.DataFrame({'when':dates,'orders':range(101,131)}))
    first={'name':'parent','operation':'filter','condition':"when >= '2026-09-01'",'save_as':'child' if operation=='filter' else 'selected'}
    second=({'name':'selected','operation':'rename','rename_mapping':{'when':'child_clock'},'save_as':'child'} if operation=='rename' else
        {'name':'selected','operation':'resample','date_col':'when','freq':'D','resample_agg':{'amount':'sum'},'save_as':'child'})
    column='child_clock' if operation=='rename' else 'when'
    args=({'name':'child','date_col':column,'target_col':'amount','periods':3,'method':'auto'} if consumer=='forecast' else
        {'datasets':'child,other','date_col':column,'metrics':'child:amount,other:orders'} if consumer=='synthesize_time_series' else
        {'inputs':['child'],'code':"df=get_dataset('child'); result={'total':int(df['amount'].sum())}",'outputs':[{'key':'total','kind':'measurement'}],'purpose':'original raw output'} if consumer=='run_python' else
        {'data':'child','chart_type':'line','x_col':column,'y_col':'amount','purpose':'exploratory','title':'Native child original values'})
    if consumer=='synthesize_time_series' and operation=='rename':
        # Both explicitly selected inputs use the same actual date-role name;
        # each still resolves to its own original source identity and clock.
        other={'name':'other','operation':'rename','rename_mapping':{'when':'child_clock'},'save_as':'other_child'}
        args['datasets']='child,other_child';args['metrics']='child:amount,other_child:orders'
    original='Use the native child and deliver only permitted actual members. Keep original parent instants distinct from child day labels and future forecast coordinates.'
    root=native_operation_request(loop,original,['transform_data',consumer])
    names=('parent','other') if consumer=='synthesize_time_series' else ('parent',)
    permission=scope(datasets=names,operations=('transformation','modeling','python','chart'))
    for source in permission['sources']:source['allow_derived']=True
    window=({'period_a':'2026-09-01T09:00:00~2026-09-14T09:00:00','period_b':'2026-09-16T09:00:00~2026-10-03T23:59:59','filters':{'date_column':'when'}} if gap else
        {'start_date':'2026-09-01T09:00:00','end_date':'2026-10-03T23:59:59','filters':{'date_column':'when'}})
    permission['output_limits']=[{'source_ref':'parent','fields':None,'row_scope':window,'granularities':['records','aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['transform_data',consumer],business_scope=permission,
        proposed=[ToolCall('actual_filter','transform_data',first)])
    first_id,filtered=native_tool_receipt(loop,'registry','transform_data',first);assert first_id and filtered['rows']==30
    if operation!='filter':assert native_tool_receipt(loop,'registry','transform_data',second)[0]
    if consumer=='synthesize_time_series' and operation=='rename':assert native_tool_receipt(loop,'registry','transform_data',other)[0]
    declaration=({'kind':'forecast','scope':{'datasets':['child'],'metrics':['amount'],'parameters':{'forecast_periods':3,'forecast_date_col':column,'forecast_method':'auto','forecast_output':'forecast'}}} if consumer=='forecast' else
        {'kind':'series','scope':{'datasets':args['datasets'].split(','),'metrics':['amount','orders'],'parameters':{'synthesis_date_col':column,'synthesis_metrics':dict(part.split(':') for part in args['metrics'].split(',')),'synthesis_output':'aligned_data'}}} if consumer=='synthesize_time_series' else
        {'kind':'chart','scope':{'datasets':['child'],'metrics':['amount'],'parameters':{'chart_type':'line'}}} if consumer=='create_chart' else
        _operation_spec(consumer,args,['child']))
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    fits=[];fit=np.polyfit
    def observed_fit(*values,**kwargs):fits.append(1);return fit(*values,**kwargs)
    monkeypatch.setattr(np,'polyfit',observed_fit)
    if consumer=='create_chart':
        from plotly.graph_objects import Figure
        def unavailable(self,**kwargs):raise RuntimeError('Fixed renderer unavailable; interactive original arrays retained.')
        monkeypatch.setattr(Figure,'to_image',unavailable)
    rid,result=native_tool_receipt(loop,'registry',consumer,args,result_kind='tool' if consumer=='create_chart' else 'data')
    assert rid and len(author.requests)==1
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    current=receipt_output_scope(loop.context,receipt)
    if consumer=='create_chart':
        assert not result.is_error
        _,graphs,_,_,_,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
        graph,=graphs
        assert (graph['id'] not in disclosure_exclusions(*current,rows,[],graphs,[]))==(not gap)
    else:
        if consumer=='forecast':
            assert [row['yhat'] for row in result['forecast']]==[31.,32.,33.] and len(fits)==2
            assert result['backtest_split']['training_points']==27 and result['backtest_split']['validation_points']==3
        elif consumer=='synthesize_time_series':assert len(result['aligned_data'])==30 and result['aligned_data'][14]['child']==15
        else:assert result['result_data']=={'total':465} and result['input_views']['child']['rows']==30
        runtime.publication_prompt(loop)
        frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        offered={row['ref'] for row in model_product_slots(json.loads(frame.view_json)).values()}
        if consumer=='run_python':
            effect,=[row for row in loop._publication_runtime.snapshot.as_dict()['effects'] if row['receipt_id']==rid]
            assert (effect['id'] in offered)==(not gap)
        else:
            claims,_=read_products(loop.context.analysis_state,receipt)
            by_path={tuple(row['basis_refs'][0]['result_path']):row for row in claims}
            path=('date_range',) if consumer=='forecast' else ('aligned_data',)
            assert (by_path[path]['id'] in offered)==(not gap)
            if consumer=='forecast':assert by_path[('forecast',)]['id'] in offered and len(fits)==2
    assert len(fits)==(2 if consumer=='forecast' else 0)
