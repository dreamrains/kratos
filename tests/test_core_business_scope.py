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


def test_ordinary_count_and_sum_deliver_without_start_plan_or_task(engine, monkeypatch):
    loop, _ = engine
    original = '计算 orders 的真实记录数和 amount 合计。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'sum_columns': ['amount']}, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('ordinary_count_sum'):
        events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    state = loop.context.analysis_state
    assert not hasattr(state, 'analysis_plan')
    assert 'start_analysis' not in author.native.calls
    assert state.accepted_answers
    receipts = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert len(receipts) == 1
    from data_agent.agent.publication.facts import load_receipt_result, load_execution_binding
    _, receipt, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipts[0]['id'])
    assert result['shape']['rows'] == 12
    assert next((field['stats']['sum'] for field in result['field_statistics'] if field['name'] == 'amount')) == 180
    dispatch = load_execution_binding(loop.context, receipt)
    assert dispatch['method'] == 'describe_dataset'
    assert dispatch['execution_authorization_ref']
    assert dispatch['input_data_identities']['orders'] == receipt['data_identities']['orders']
    assert receipt['product_ref']




def test_later_round_filter_uses_real_parent_receipt_and_keeps_complete_result(engine):
    loop, _ = engine
    original = '从 orders 取 amount 大于 10 的记录，再计算筛选后真实记录数和 amount 合计。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'selected', 'sum_columns': ['amount']}, preparatory_calls=[('transform_data', {'name': 'orders', 'operation': 'filter', 'params': '{"condition":"amount > 10"}', 'save_as': 'selected'})], authorization_permissions='all')
    author.native.batch_actions = False
    author.native.coalesce_tools = set()
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    state = loop.context.analysis_state
    assert state.accepted_answers
    assert len(author.native.authorization_requests) == 1
    assert 'start_analysis' not in author.native.calls
    receipt = next((r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'))
    from data_agent.agent.publication.facts import load_receipt_result
    result = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])[2]
    assert result['shape']['rows'] == 6
    assert next((f['stats']['sum'] for f in result['field_statistics'] if f['name'] == 'amount')) == 120
    parent = next((r for r in state.tool_receipts if r['tool_name'] == 'transform_data'))
    assert parent['data_identities']['selected'] == receipt['input_data_identities']['selected']


def test_saved_answer_and_complete_products_survive_cold_read(engine):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import read_products
    loop, _ = engine
    original = '计算 orders 的真实记录数和 amount 合计。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'sum_columns': ['amount']}, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    warm = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    cold = load_analysis_state(loop.session_id)
    receipt = next((r for r in cold.tool_receipts if r['tool_name'] == 'describe_dataset'))
    from contextvars import Context

    def cold_read():
        return (read_answer(loop.session_id, cold.accepted_answers[-1]), read_products(cold, receipt))
    answer, (claims, gaps) = Context().run(cold_read)
    assert answer == warm
    assert any((c['value'] == 12 and c['target'].get('statistic') == 'rows' for c in claims))
    assert any((c['value'] == 180 and c['target'].get('statistic') == 'sum' for c in claims))
    assert all((c['basis_refs'][0]['receipt_id'] == receipt['id'] for c in claims))
    assert receipt['detail_ref'] and receipt['execution_binding_ref'] and receipt['product_ref']


def test_file_input_receipt_authorizes_later_round_alias_without_derived_grant(engine):
    import hashlib
    loop, cfg = engine
    source = cfg.workspace_resolved / 'inbox' / 'scope-input.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b'amount\n10\n20\n')
    original = '读取 scope-input.csv 为 loaded，只计算 loaded 的真实记录数。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'loaded', 'sum_columns': []}, preparatory_calls=[('load_data', {'source': str(source), 'name': 'loaded'})], authorization_permissions='all')
    author.native.batch_actions = False
    author.native.coalesce_tools = set()
    grant = scope(datasets=(), operations=('data_input', 'inspection'))
    grant['files'] = [{'path': str(source), 'sha256': 'sha256:' + hashlib.sha256(source.read_bytes()).hexdigest()}]
    grant['sources'] = [{'source_ref': str(source), 'operations': ['data_input', 'inspection'], 'fields': None, 'row_scope': None, 'allow_derived': False}]
    author.native.authorization_scope = grant
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    from data_agent.agent.publication.facts import load_receipt_result
    state = loop.context.analysis_state
    receipt = next((r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'))
    assert load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])[2]['shape']['rows'] == 2
    assert len(author.native.authorization_requests) == 1 and state.accepted_answers
    assert 'orders' not in receipt['data_identities']






def test_independent_sources_join_the_same_business_only_when_actually_used(engine):
    import pandas as pd
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    persist_original_data(loop,'second',pd.DataFrame({'amount':[999]}))
    original='分别计算 orders 和 second 的真实记录数与 amount 合计。'
    author=_NativeProductModel('',None,None,{},[],preparatory_calls=[
        ('describe_dataset',{'name':name,'record_count':True,'sum_columns':['amount']})
        for name in ('orders','second')],batch_actions=False, authorization_permissions='all')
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




def test_optional_business_scope_after_inspection_keeps_the_same_actual_owner(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    original='检查 orders 的结构，再报告真实记录数与 amount 合计。'
    author=_NativeProductModel('',None,None,{},[],preparatory_calls=[
        ('quick_profile',{'name':'orders'}),
        ('start_analysis',{'datasets':['orders']}),
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})],batch_actions=False, authorization_permissions='all')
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
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}], authorization_permissions='all')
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



































































































































from tests.support.execution_authorization import business_scope as scope, authorize_description_request as authorize
