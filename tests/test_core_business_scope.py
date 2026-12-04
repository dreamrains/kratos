
from data_agent.session.history import committed_answer_refs
from tests.support.rendered_text import span_text
from tests.support.scope_probe import require_session_scope
"""Business-scope authorization and direct native calculation regressions."""
from tests.support.component_drafts import model_product_slots
from copy import deepcopy
from tests.support.publication_inputs import persist_original_data
from tests.support.source_units import external_source_write
from tests.support.publication_runtime import native_tool_receipt
from tests.support.rendered_text import table_rows,visible_text
from tests.test_shared_contract_normal_chains import engine as detached_engine

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import AppClient, declare_review_original


def test_scope_permits_later_native_method_and_technical_correction(engine):
    loop,_=engine
    loop._grant_session_sources()
    require_session_scope(loop,'preview_data',{'name':'orders','n':5})
    require_session_scope(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
    preview_id,preview=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':5})
    described_id,described=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
    assert preview_id and preview['rows']==5,preview
    assert described_id and described['shape']['rows']==12,described
    assert not hasattr(loop.context.analysis_state,'analysis_plan')


def test_ordinary_count_and_sum_deliver_without_start_plan_or_task(engine, monkeypatch):
    loop, _ = engine
    original = '计算 orders 的真实记录数和 amount 合计。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'sum_columns': ['amount']})
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('ordinary_count_sum'):
        events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    state = loop.context.analysis_state
    assert not hasattr(state, 'analysis_plan')
    assert 'start_analysis' not in author.native.calls
    assert committed_answer_refs(state.session_id)
    receipts = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert len(receipts) == 1
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.tool_execution import load_execution_binding
    _, receipt, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipts[0]['id'])
    assert result['shape']['rows'] == 12
    assert next((field['stats']['sum'] for field in result['field_statistics'] if field['name'] == 'amount')) == 180
    dispatch = load_execution_binding(loop.context, receipt)
    assert dispatch['method'] == 'describe_dataset'
    assert dispatch['method_parameters'] and dispatch['input_data_identities']
    assert dispatch['input_data_identities']['orders'] == receipt['data_identities']['orders']
    assert receipt['product_ref']


def test_later_round_filter_uses_real_parent_receipt_and_keeps_complete_result(engine):
    loop, _ = engine
    original = '从 orders 取 amount 大于 10 的记录，再计算筛选后真实记录数和 amount 合计。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'selected', 'sum_columns': ['amount']}, preparatory_calls=[('transform_data', {'name': 'orders', 'operation': 'filter', 'params': '{"condition":"amount > 10"}', 'save_as': 'selected'})])
    author.native.batch_actions = False
    author.native.coalesce_tools = set()
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    state = loop.context.analysis_state
    assert committed_answer_refs(state.session_id)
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
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'sum_columns': ['amount']})
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    warm = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    cold = load_analysis_state(loop.session_id)
    receipt = next((r for r in cold.tool_receipts if r['tool_name'] == 'describe_dataset'))
    from contextvars import Context

    def cold_read():
        return (read_answer(loop.session_id, committed_answer_refs(cold.session_id)[-1]), read_products(cold, receipt))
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
    author = AppClient(loop, 'describe_dataset', {'name': 'loaded', 'sum_columns': []}, preparatory_calls=[('load_data', {'source': str(source), 'name': 'loaded'})])
    author.native.batch_actions = False
    author.native.coalesce_tools = set()
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    from data_agent.agent.publication.facts import load_receipt_result
    state = loop.context.analysis_state
    receipt = next((r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'))
    assert load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])[2]['shape']['rows'] == 2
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
        for name in ('orders','second')],batch_actions=False)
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


@pytest.mark.parametrize('constrained',[False,True])
def test_sql_scope_allows_later_query_correction_and_keeps_explicit_query_limit(engine,constrained):
    import sqlite3
    from data_agent.llm.client import ToolCall
    from data_agent.agent.request_context import stage_local_sources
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
    source_bytes = database.read_bytes()
    stage_local_sources(loop, [str(database)])
    frame = kernel_request_frame(loop,['load_sql'],'只读查询该 SQLite 的 orders；允许调整查询条件。')
    loop._grant_session_sources()
    require_session_scope(loop,'load_sql',first)
    # The constrained author supplies only the original query. The host
    # enforces the real database grant and read-only execution on either route.
    queries = [(first, [10, 20])] if constrained else [(first, [10, 20]), (second, [20])]
    for index,(args,expected) in enumerate(queries):
        events=list(loop._invoke_tool(ToolCall('sql-'+str(index),'load_sql',args),0,frame))
        assert not [e for e in events if e['type'] in {'error','tool_issue','suspended'}],events
        frame=kernel_request_frame(loop,['load_sql'])
        require_session_scope(loop,'describe_dataset',{'name':args['name'],'record_count':True})
        assert loop.context.workspace.get(args['name'])['amount'].tolist()==expected
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_sql']
    assert [r['arguments']['query'] for r in receipts] == [args['query'] for args, _ in queries]
    assert database.read_bytes() == source_bytes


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
    answer=read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['requirement_outcomes']
    shown={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert any(c['id'] in shown and c['value']==12 and c['target'].get('statistic')=='rows'
        for c in answer['source_snapshot']['claims'])


