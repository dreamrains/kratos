
from data_agent.session.history import committed_answer_refs
from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
from data_agent.tools.registry import registry
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, confirmed_component_snapshot, persist_component_answer
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
"""Publication contract tests: statistics. Shared fixtures have one owner."""
from data_agent.agent.publication.contracts import encode
from tests.test_trusted_publication_semantics import execute
from types import SimpleNamespace
import hashlib
import json
import pytest
from tests.support.publication_runtime import AppClient, draft, request

@pytest.mark.parametrize("values,total",[([10]*12,120),([22400,0.051,0.01417],22400.06517),([9007199254740993,1],9007199254740994),([9000000000000000000,9000000000000000000],18000000000000000000),([None,None],None)])
def test_descriptive_total_is_measured_by_original_tool_without_rounding_or_missing_value_grant(engine,values,total):
    import pandas as pd
    loop,_=engine
    column=pd.Series(values,dtype="float64") if total is None else pd.Series(values)
    persist_original_data(loop,"orders",pd.DataFrame({"amount":column}))
    request(loop,"金额原值合计",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}})
    _,original=execute(loop,"describe_dataset",{"name":"orders"})
    measured=original["field_statistics"][0]["stats"]["sum"]
    assert measured==pytest.approx(total,rel=0,abs=1e-10) if type(total) is float else measured==total
    snap=component_snapshot(loop);req=snap.as_dict()["requirements"][0]
    from tests.support.component_drafts import selected_product_ids
    owned=[c for c in snap.as_dict()["claims"] if c["id"] in selected_product_ids(snap.as_dict(),loop=loop)["claim"]]
    import data_agent.agent.publication.runtime as _runtime
    def _gap_uncomputed_sum(loop_,request_):
        # The duty ledger exited: the review owns completeness. The required
        # amount sum was never computed for this all-None column, so the fixed
        # reviewer refuses the request coverage instead of the host ledger.
        from tests.support.audit_return import bind as _bind, document as _document
        rows=[]
        for p in request_['parts']:
            row={'part_id':p['part_id'],'disposition':'accept',
                 'reason':'固定本地裁决：可交付的开放内容与已核成员保留。',
                 'evidence_refs':p.get('support_refs') or p.get('requirement_ids', [])}
            if p.get('kind')=='request':
                row.update(disposition='gap', reason='必需的 amount 合计未计算，审核拒绝原问覆盖。')
            rows.append(row)
        return _bind(request_,_document(request_,rows))
    original_review=_runtime._review_once
    if total is None:
        _runtime._review_once=_gap_uncomputed_sum
    try:
        body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    finally:
        _runtime._review_once=original_review
    if total is None:
        # The ledger's not_computed verdict exited with its missing-claims
        # settlement: the fixed reviewer refuses the coverage of an uncomputed
        # required sum, and nothing of the request is fulfilled.
        assert not owned and loop._accepted_answer["requirement_outcomes"][0]["status"]=="failed"
        assert any('未计算' in o["reason"] for o in loop._accepted_answer["requirement_outcomes"]),loop._accepted_answer["requirement_outcomes"]
        assert any(c["label"]=="记录数" and c["value"]==2 for c in snap.as_dict()["claims"])
    else:
        assert len(owned)==1 and owned[0]["value"]==measured and type(owned[0]["value"]) is type(measured) and owned[0]["unit"] is None
        assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"


def test_uncomputed_selected_cost_and_insufficient_incremental_effect_have_distinct_public_gaps(engine):
    from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    text="计算所选成本口径下净收益；判断促销增量"
    root=request(loop,text,{'kind': 'table', 'scope': {'datasets': ['orders'], 'metrics': ['net_profit']}})
    state=loop.context.analysis_state
    children=install_requirement_fixtures(state,[requirement_fixture(loop.session_id,load_canonical_history(loop.session_id),loop.messages[-1]['request_id'],
        text[text.index('判断'):],source_start=text.index('判断'),semantic_kind='gap',business_scope={})])
    declare_review_original(loop,original=text[text.index('判断'):])
    execute(loop,"describe_dataset",{"name":"orders"})
    bindings={root['id']:{'gap':{'status':'not_computed','reason':'所选成本口径下的净收益未计算。'}},
              children[0]:{'gap':{'status':'evidence_insufficient','reason':'没有促销增量的独立证据。'}}}
    snap=component_snapshot(loop,requirement_ids=[root['id'],*children],bindings=bindings);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    statuses={r["status"] for r in loop._accepted_answer["requirement_outcomes"]}
    assert statuses=={"not_computed","evidence_insufficient"}
    assert any(c["target"].get("statistic")=="sum" and c["value"]==180 for c in snap.as_dict()["claims"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    assert {p["status"] for p in read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])["requirement_outcomes"]}==statuses


@pytest.mark.parametrize("values,statistic,expected",[([0.051,0.01417],"min",0.01417),([0.051,0.01417],"mean",0.032585),([9007199254740993,9007199254740994],"min",9007199254740993)])
def test_original_description_statistics_do_not_round_or_float_cast_observed_endpoints(engine,values,statistic,expected):
    import pandas as pd
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"amount":values}))
    request(loop,"该指标的原统计值",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': statistic}})
    _,result=execute(loop,"describe_dataset",{"name":"orders"})
    value=result["field_statistics"][0]["stats"][statistic]
    assert value==pytest.approx(expected,rel=0,abs=1e-16) if type(expected) is float else value==expected
    if type(expected) is int: assert type(value) is int
    snap=component_snapshot(loop).as_dict();req=snap["requirements"][0]
    from tests.support.component_drafts import selected_product_ids
    owned=[c for c in snap["claims"] if c["id"] in selected_product_ids(snap,loop=loop)["claim"]]
    assert len(owned)==1 and owned[0]["value"]==value and type(owned[0]["value"]) is type(value)


@pytest.mark.parametrize("streaming",[False,True])
def test_mixed_consultation_keeps_explicit_result_obligation(engine,monkeypatch,streaming):
    """The nine route labels cannot erase an explicit same-turn calculation."""
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    content="Explain the mean; calculate amount mean on orders"
    # Establish the unmodified engine table's real source/quality contract
    # before this independent original mixed request; no planner decides intent.
    source=cfg.workspace_resolved/"inbox"/"mixed-mean-original.csv"
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(loop.context.workspace.get("orders").to_csv(index=False).encode("utf-8"))
    from tests.support.publication_inputs import load_original_input
    loaded,ingested=load_original_input(loop,source,'orders',action='reload_data',
        original="按原engine CSV建立orders来源合同，供后续同表均值测试。")
    assert loaded and ingested["status"]=="loaded",ingested
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    client=_NativeProductModel(content,'orders','describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']},[],
        terminal_content=[{'purpose':'knowledge','text':'A mean divides a total by the observation count.'}],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'mean','metric':'amount'}])
    loop.client=client;loop.auxiliary_llm_client=client
    if streaming:
        declare_review_original(loop,original=content)
        events=list(loop.stream_turn(content))
        assert not [e for e in events if e["type"]=="error"],events
        body="".join(e["text"] for e in events if e["type"]=="text_delta")
    else:
        declare_review_original(loop,original=content)
        body=loop.run_turn_structured(content).content
    ref=load_session(loop.session_id)["messages"][-1]["answer_ref"]
    accepted=read_answer(loop.session_id,ref)
    assert [o['status'] for o in accepted['requirement_outcomes']]==['answered']
    root=accepted['source_snapshot']['requirements'][0]
    assert root['request_root'] and root['text']==content
    selected=set(published_refs(accepted,'claim'))
    values=[c['value'] for c in accepted['source_snapshot']['claims'] if c['id'] in selected and c.get('target',{}).get('statistic')=='mean']
    assert values==[15.0] and '15' in body and 'A mean' in body
    assert accepted['audit_status']=='reviewed' and len(client.audit_requests)==1
    assert 'record_analysis_plan' not in client.calls
    message=next(row for row in reversed(loop.messages) if row.get('role')=='tool' and row.get('name')=='describe_dataset')
    pinned=message['tool_receipt_ref']
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==pinned['receipt_id'])
    assert pinned['detail_ref']==receipt['detail_ref']
    raw=(cfg.sessions_resolved/loop.session_id/pinned['detail_ref']['path']).read_bytes()
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==pinned['detail_ref']['sha256']


@pytest.mark.parametrize('choice,expected', [('coupon', 96), ('both', 86), ('skipped', None), ('unconfirmed', None), ('changed_data', None)])
@pytest.mark.parametrize('streaming', [False, True])
def test_confirmed_accounting_formula_uses_only_original_group_sums(engine, monkeypatch, choice, expected, streaming):
    import pandas as pd
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    persist_original_data(loop, 'orders', pd.DataFrame({'group': ['a'] * 6 + ['b'] * 6, 'amount': [10] * 12, 'coupon': [2] * 12, 'channel': [1] * 10 + [0] * 2}))
    content = '计算账面净收益'
    mapping = {'exact_span': '账面净收益', 'dataset': 'orders', 'column': 'amount', 'cost_scopes': [['coupon'], ['coupon', 'channel']]}
    args = {'name': 'orders', 'operation': 'group_aggregate', 'group_by': ['group'], 'aggregations': [{'column': col, 'functions': ['sum']} for col in ['amount', 'coupon', 'channel']]}
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    question_author = AppClient(loop, 'transform_data', args, preparatory_calls=[('start_analysis', {'datasets': ['orders']}), ('ask_user_question', {'question': '确认账面计算公式', 'options': [], 'measurement_mapping': encode(mapping)})])
    loop.client = loop.auxiliary_llm_client = question_author
    declare_review_original(loop, original=content)
    suspended = loop.run_turn_structured(content)
    assert isinstance(suspended, SuspendedForConfirmation)
    service = confirmation_runtime.confirmation_service(loop)
    record = service.get(loop.session_id, suspended.confirmation_id)
    assert record.source == 'host_measurement_mapping.v1' and record.resolution_params['measurement_mapping']['exact_span'] == '账面净收益'
    response = 'skipped' if choice == 'skipped' else 'unconfirmed' if choice == 'unconfirmed' else record.options[0 if choice == 'coupon' else 1].value
    if choice == 'changed_data':
        external_source_write(loop, 'orders', pd.DataFrame({'group': ['c'], 'amount': [100], 'coupon': [2], 'channel': [1]}))
    args = {'name': 'orders', 'operation': 'group_aggregate', 'group_by': ['group'], 'aggregations': [{'column': col, 'functions': ['sum']} for col in ['amount', 'coupon', 'channel']]}
    calculation_author = AppClient(loop, 'transform_data', args)
    calculation_author.native.expected_result_available = expected is not None
    calculation_author.native.product_filters = [{'kind': 'claim', 'tool': 'transform_data', 'dataset': 'orders', 'statistic': 'accounting_net'}]
    declare_review_original(calculation_author, original=content)
    loop.client = loop.auxiliary_llm_client = calculation_author
    if streaming:
        events = list(loop.resume_turn_streaming(record.confirmation_id, response, expected_version=record.version, idempotency_key='accounting_choice'))
        errors = [e for e in events if e['type'] == 'error']
        if choice == 'changed_data':
            assert errors
        else:
            assert not errors, events
        body = ''.join((e['text'] for e in events if e['type'] == 'text_delta'))
    else:
        body = loop.resume_turn(record.confirmation_id, response, expected_version=record.version, idempotency_key='accounting_choice').content
    if choice == 'changed_data':
        current = service.get(loop.session_id, record.confirmation_id)
        assert current.status.value == 'expired' and current.response is None
        assert not any((r['tool_name'] == 'transform_data' for r in loop.context.analysis_state.tool_receipts))
        assert not committed_answer_refs(loop.session_id) and (not calculation_author.native.calls)
        return
    terminal = load_session(loop.session_id)['messages'][-1]
    accepted = read_answer(loop.session_id, terminal['answer_ref'])
    owned = [c for c in accepted['source_snapshot']['claims'] if c.get('target', {}).get('statistic') == 'accounting_net']
    if expected is None:
        assert not owned and accepted['requirement_outcomes'][0]['status'] != 'answered'
    else:
        assert len(owned) == 1 and float(owned[0]['value']) == expected
        assert owned[0]['derivation']['confirmation_id'] == record.confirmation_id
        assert owned[0]['derivation']['response_id'] == 'accounting_choice'
        assert owned[0]['unit'] is None and owned[0]['label'] == '账面净收益'
        assert len(owned[0]['basis_refs']) == 2 * (2 if choice == 'coupon' else 3)
        assert accepted['requirement_outcomes'][0]['status'] == 'answered' and str(expected) in body, [m.get('content') for m in loop.messages if m.get('role') == 'tool']
    assert len(calculation_author.native.audit_requests) == 1 and accepted['body'] == body

def test_repeated_accounting_choices_keep_distinct_user_sources(engine):
    import pandas as pd
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.session.history import load_canonical_history
    from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
    loop,cfg=engine
    persist_original_data(loop,"orders",pd.DataFrame({"group":["a","b"],"amount":[60,60],"coupon":[12,12],"channel":[5,5]}))
    service=ConfirmationService(cfg.sessions_resolved,action_registry=build_action_registry())
    from tests.test_native_business_contracts import seed
    from data_agent.llm.client import ToolCall
    seed(loop)
    previous=None
    for i,content in enumerate(["首次账面净收益","重新计算账面净收益"]):
        request(loop,content)
        declare_review_original(loop,original=content,proposals=[{'kind':'measurement',
            'scope':{'datasets':['orders'],'metrics':['账面净收益'],'quantity':'value'}}])
        history=load_canonical_history(loop.session_id);source=history.messages[-1]["request_id"]
        if previous:
            prior=next(r for r in loop.context.analysis_state.answer_requirements if r['id']==previous)
            prior.update(lifecycle_status='withdrawn',retired_by={'source_message_ref':source,'source_start':0,'source_end':len(content)})
            loop.context.analysis_state.requirement_revision+=1
        current=next(r for r in loop.context.analysis_state.answer_requirements if r["source_message_ref"]==source and r["lifecycle_status"]=="active")
        previous=current["id"]
        execute(loop,'start_analysis',{'datasets':['orders'],'obligations':[
            {'kind':'measurement','scope':{'datasets':['orders'],'metrics':['账面净收益'],'quantity':'value'}}]})
        history=load_canonical_history(loop.session_id)
        candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id="choice"+str(i),workspace=loop.context.workspace,canonical_history=history,source_message_ref=source,exact_span="账面净收益",dataset="orders",column="amount",cost_scopes=[["coupon"],["coupon","channel"]])
        service.request(candidate);version=service.checkpoint(loop.session_id).version
        service.respond(loop.session_id,candidate.confirmation_id,candidate.options[i].value,version,"choice"+str(i))
    execute(loop,"transform_data",{"name":"orders","operation":"group_aggregate","group_by":["group"],"aggregations":[{"column":col,"functions":["sum"]} for col in ["amount","coupon","channel"]]})
    snap=confirmed_component_snapshot(loop);host=snap.as_dict()
    current_req=next(r for r in host["requirements"] if r["id"]==previous)
    from tests.support.component_drafts import selected_product_ids
    owned=[c for c in host["claims"] if c["id"] in selected_product_ids(host,loop=loop)["claim"]]
    assert len(owned)==1 and float(owned[0]["value"])==86
    assert owned[0]["derivation"]["response_id"]=="choice1"
    assert len({c["id"] for c in host["claims"]})==len(host["claims"])


@pytest.mark.parametrize("kind,needs_data",[("knowledge",False),("result",True)])
def test_no_data_prompt_preserves_consultation_route(http_engine,monkeypatch,kind,needs_data):
    from data_agent.agent.loop import AgentLoop
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    original='Explain a method' if kind=='knowledge' else 'Compute a current amount'
    author=_NativeProductModel('',None,'list_data' if needs_data else None,{} if needs_data else None,[],
        expected_result_available=False if needs_data else True,
        expected_root_kind=kind,terminal_content=[{'purpose':'limitation' if needs_data else 'knowledge',
            'text':'No current dataset supports this computation; provide the amount data first.' if needs_data else
                   'Regression describes a conditional relationship; association alone does not prove causation.'}])
    loop=AgentLoop(client=author,session_id='no-data-consultation')
    loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    answer=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
    assert len(author.audit_requests)==1
    assert [p['text'] for p in author.audit_requests[0]['parts'].values() if p['kind']=='request']==[original]
    assert not any(r['tool_name'] not in {'list_data','tool_search'} for r in loop.context.analysis_state.tool_receipts)
    assert all((o['status']!='answered')==needs_data for o in answer['requirement_outcomes'])


def test_confirmation_record_change_before_commit_preserves_prior_history(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from tests.test_native_business_contracts import seed
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from dataclasses import replace
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.models import ConfirmationEvent,ConfirmationOption
    loop,cfg=engine;seed(loop)
    original='确认金额后计算记录数'
    args={'name':'orders','record_count':True,'sum_columns':['amount']}
    model=_NativeProductModel(original,'orders','describe_dataset',args,[],[
        ('start_analysis',{'datasets':['orders']}),
        ('ask_user_question',{'measurement_mapping':{'exact_span':'金额','dataset':'orders','column':'amount'}})])
    model.coalesce_tools={'start_analysis','ask_user_question','describe_dataset'}
    model.product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders'}]
    loop.client=loop.auxiliary_llm_client=model
    first=observed_turn(loop,original)
    assert isinstance(first,SuspendedForConfirmation)
    service=confirmation_runtime.confirmation_service(loop)
    record=service.checkpoint(loop.session_id)
    model.actions=[('describe_dataset',args)]
    def change_before_commit(loop,message,body):
        assert '12' in body and loop._accepted_answer['audit_status']=='reviewed'
        refs=loop._accepted_answer['source_snapshot']['confirmation_refs']
        assert len(refs)==1 and refs[0]['confirmation_id']==record.confirmation_id
        current=service.get(loop.session_id,record.confirmation_id)
        assert current.response=='raw' and current.response_id=='original_choice'
        changed=replace(current,version=current.version+1,options=current.options+(ConfirmationOption('changed scope','other'),))
        ConfirmationStore(cfg.sessions_resolved,loop.session_id).append(ConfirmationEvent(
            event_id='changed_scope',confirmation_id=current.confirmation_id,session_id=loop.session_id,
            event_type='changed',version=changed.version,occurred_at=current.updated_at,record=changed))
    with observe_commit(change_before_commit) as records:
        loop.resume_turn(record.confirmation_id,'raw',expected_version=record.version,idempotency_key='original_choice')
    assert len(records)==1 and records[0]['error'],records
    assert records[0]['before'].messages==records[0]['after'].messages
    assert not committed_answer_refs(loop.session_id)


@pytest.mark.parametrize('prior_message', [False, True])
@pytest.mark.parametrize('streaming', [False, True])
def test_actual_question_tool_generates_host_accounting_options_and_resumes_same_obligation(engine, monkeypatch, streaming, prior_message):
    import pandas as pd
    from data_agent.tools import interaction
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop, _ = engine
    persist_original_data(loop, 'orders', pd.DataFrame({'group': ['a', 'b'], 'amount': [60, 60], 'coupon': [12, 12], 'channel': [5, 5]}))
    content = '计算账面净收益'
    mapping = {'exact_span': '账面净收益', 'dataset': 'orders', 'column': 'amount', 'cost_scopes': [['coupon'], ['coupon', 'channel']]}
    if prior_message:
        from data_agent.session.history import save_session
        loop.messages.append({'role': 'user', 'content': content, 'request_id': 'msg_prior_accounting'})
        save_session(loop.messages, loop.session_id, extra_meta={'publication_schema': CURRENT_ANSWER_SCHEMA})
    formula_args = {'name': 'orders', 'operation': 'group_aggregate', 'group_by': ['group'], 'aggregations': [{'column': col, 'functions': ['sum']} for col in ['amount', 'coupon', 'channel']]}
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    question_author = AppClient(loop, 'transform_data', formula_args, preparatory_calls=[('start_analysis', {'datasets': ['orders']}), ('ask_user_question', {'question': '确认账面计算公式', 'options': [], 'measurement_mapping': encode(mapping)})])
    loop.client = loop.auxiliary_llm_client = question_author
    if streaming:
        declare_review_original(loop, original=content)
        events = list(loop.stream_turn(content))
        assert len([e for e in events if e['type'] == 'suspended']) == 1, [m.get('content') for m in loop.messages if m.get('role') == 'tool']
        assert not [e for e in events if e['type'] == 'text_delta']
        record = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    else:
        declare_review_original(loop, original=content)
        suspended = loop.run_turn_structured(content)
        assert isinstance(suspended, SuspendedForConfirmation), [m.get('content') for m in loop.messages if m.get('role') == 'tool']
        record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, suspended.confirmation_id)
    current_source = next((m['request_id'] for m in reversed(loop.messages) if m.get('role') == 'user'))
    assert record.resolution_params['measurement_mapping']['source_message_ref'] == current_source
    assert current_source != 'msg_prior_accounting'
    chosen = record.options[1]
    assert not any((r['tool_name'] == 'transform_data' for r in loop.context.analysis_state.tool_receipts))
    assert json.loads(chosen.value)['cost_columns'] == ['coupon', 'channel'] and 'SUM' in chosen.description
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    loop.client = AppClient(loop, 'transform_data', {'name': 'orders', 'operation': 'group_aggregate', 'group_by': ['group'], 'aggregations': [{'column': col, 'functions': ['sum']} for col in ['amount', 'coupon', 'channel']]})
    loop.client.native.product_filters=[{'kind':'claim','tool':'transform_data','dataset':'orders','statistic':'accounting_net'}]
    loop.auxiliary_llm_client = loop.client
    declare_review_original(loop, original=content)
    if streaming:
        events = list(loop.resume_turn_streaming(record.confirmation_id, chosen.value, expected_version=record.version, idempotency_key='actual_question_choice'))
        assert not [e for e in events if e['type'] == 'error'], events
        body = ''.join((e['text'] for e in events if e['type'] == 'text_delta'))
    else:
        body = loop.resume_turn(record.confirmation_id, chosen.value, expected_version=record.version, idempotency_key='actual_question_choice').content
    answer = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert answer['body'] == body and '86' in body and (answer['requirement_outcomes'][0]['status'] == 'answered')
    assert len(loop.context.analysis_state.answer_requirements) == 1


@pytest.mark.parametrize("marker,tool,kind",[
    ("B01-DESCRIBE","describe_dataset","result"),
    ("B05-PY","run_python","result"),
    ("B01-ACTION","compare_periods","conditional_action"),
    ("B01-ACTION-MULTI-RISK","compare_periods","conditional_action"),
    ("B01-ACTION-MULTI-NEG","compare_periods","conditional_action"),
])
def test_existing_rehearsal_emits_only_current_draft_and_bounded_audit(engine,marker,tool,kind):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace,_write_fixtures
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,cfg=engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True,exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    trace=RunTrace(cfg.workspace_resolved.parent)
    dataset="action_sales" if kind=="conditional_action" else "f_sales"
    content='【'+marker+'】'+('有条件行动建议' if kind=='conditional_action' else '当前原始金额和记录数')
    client=ScriptedClient(trace)
    from tests.support.publication_inputs import original_file_grants
    loop.client=loop.auxiliary_llm_client=client
    declare_review_original(loop,original=content)
    events=list(loop.stream_turn(content))
    stored=load_session(loop.session_id)
    messages=[m for m in stored['messages'] if m.get('answer_ref')]
    if marker.endswith('NEG'):
        # The frozen entry holds an unknown product back as a local diagnostic: the
        # turn completes, nothing similar is chosen and the marker is not published.
        assert not [e for e in events if e['type'] in {'error','suspended'}],events
        assert len(messages)==1 and any(r['tool_name']==tool for r in loop.context.analysis_state.tool_receipts)
        answer=read_answer(loop.session_id,messages[-1]['answer_ref'])
        held=[i for i in answer['issues'] if i['code']=='product_reference_unknown']
        assert held and all(i.get('name')=='product_999999' for i in held),answer['issues']
        assert 'product_999999' not in answer['body'] and answer['source_snapshot']['claims']
        return
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    answer=read_answer(loop.session_id,messages[-1]['answer_ref']);body=answer['body']
    assert body==''.join(e['text'] for e in events if e['type']=='text_delta') and answer['source_snapshot']['claims']
    assert len([r for r in answer['source_snapshot']['requirements'] if r.get('request_root')])==1
    if marker=="B01-DESCRIBE":
        assert any(c["label"]=="记录数" and c["value"]==12 for c in answer["source_snapshot"]["claims"])
        assert any(c["value"]==120 for c in answer["source_snapshot"]["claims"])
        assert answer["requirement_outcomes"][0]["status"]=="answered",answer["requirement_outcomes"]
    elif marker=="B05-PY":
        values=[c["value"] for c in answer["source_snapshot"]["claims"] if c["target"]["tool"]=="run_python"]
        assert sorted(values)==[12,120.0]
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='run_python')
        from data_agent.agent.publication.facts import load_receipt_result
        raw=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
        assert raw['result_data']['date_min']=='2026-09-01 00:00:00' and raw['result_data']['date_max']=='2026-09-12 00:00:00'
    elif marker=="B01-ACTION":
        assert "否则暂停增加预算并复核" in body
        assert answer["requirement_outcomes"][0]["status"]=="answered"
    elif marker.endswith("RISK"):
        assert "现在必须立即暂停增加预算" not in body
        assert any(t["kind"]=="text" and t["disposition"]=="reject" for t in answer["render_trace"])
        assert not any(i['code'].startswith('audit_') for i in answer['issues'])
    events=[json.loads(line) for line in trace.path.read_text(encoding="utf-8").splitlines()]
    assert sum(e["event"]=="scripted_semantic_audit" for e in events)<=1
    assert not any(e["event"]=="forbidden_provider_transport" for e in events)


@pytest.mark.parametrize("compressed",[False,True])
def test_current_branch_inherits_chat_and_continues_with_independent_authority(engine,compressed):
    from data_agent.session.history import branch_session,load_session,load_canonical_history,list_branches,save_session
    from data_agent.agent.publication.runtime import require_writable
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.requirements import project_requirements
    loop,cfg=engine
    request(loop,"计算父会话记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders","record_count":True,"sum_columns":[]})
    snapshot=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    parent_answer=load_session(loop.session_id)["messages"][-1]["answer_ref"]
    if compressed:
        from data_agent.agent.compact import compact_history,CompactState
        from data_agent.session.history import load_canonical_history, save_model_context
        for i in range(12):
            loop.messages.extend([{"role":"user","content":"历史讨论"+str(i),"request_id":"parent_later_"+str(i)},{"role":"assistant","content":"历史说明"}])
        summary=SimpleNamespace(chat=lambda *a,**kw:SimpleNamespace(text="父会话已讨论统计概念。"))
        save_session(loop.messages,loop.session_id,extra_meta={"publication_schema":CURRENT_ANSWER_SCHEMA})
        base = load_canonical_history(loop.session_id)
        state = CompactState()
        compact_history(loop.session_id, summary, base.messages, state)
        save_model_context(loop.session_id, state, base)
    parent_root=cfg.sessions_resolved/loop.session_id
    before={p.relative_to(parent_root).as_posix():p.read_bytes() for p in parent_root.rglob("*") if p.is_file()}
    result=branch_session(loop.session_id,"继续讨论")
    assert result["success"]
    child_id=result["session_id"]
    saved=load_session(child_id)
    assert saved["publication_schema"]==CURRENT_ANSWER_SCHEMA
    assert saved["forked_from"]==loop.session_id and saved["data_file"]==""
    require_writable(child_id)
    assert any(b["session_id"]==child_id for b in list_branches(loop.session_id))
    assert not any(m.get("answer_ref") for m in saved["messages"])
    if not compressed:
        inherited=saved["messages"][-1]
        assert inherited["content"]==body and inherited["inherited_answer_ref"]["session_id"]==loop.session_id
        assert inherited["inherited_answer_ref"]["answer_id"]==parent_answer["answer_id"]
    from contextvars import Context
    child_context=Context()
    child=child_context.run(AgentManager(client_factory=lambda **kw:object()).get_or_create,child_id)
    state=child.context.analysis_state
    assert not committed_answer_refs(state.session_id) and not state.tool_receipts and not state.evidence_records and not state.answer_requirements
    def verify_child():
        with use_agent_context(child.context):
            assert child.context.workspace.list_datasets()=={}
            request(child,"解释相关与因果的区别",kind="knowledge")
            current=component_snapshot(child,mode='consultation');host=current.as_dict()
            assert host["claims"]==[] and host["mode"]=="consultation"
            rid=host["requirements"][0]["id"]
            raw=encode({"schema":CURRENT_ANSWER_SCHEMA,"sections":[{"requirement_ids":[rid],"parts":[{"kind":"text","purpose":"knowledge","text":"相关关系不能独自识别因果。","claim_refs":[]}]}]})
            text,error=component_candidate(child,snapshot=current,sections=_component_json.loads(raw).get('sections', []));assert error is None and persist_component_answer(child,{"role":"assistant"},text) is None
            assert read_answer(child_id,load_session(child_id)["messages"][-1]["answer_ref"])["source_snapshot"]["claims"]==[]
            assert load_session(child_id)["forked_from"]==loop.session_id
            if compressed:
                # Copied canonical transcripts preserve chat provenance, not data authority.
                original=loop.context.analysis_state.answer_requirements
                projection=project_requirements(SimpleNamespace(answer_requirements=original),load_canonical_history(child_id),{})
                assert projection[0]["gap"]["status"]=="evidence_insufficient"
                assert projection[0]['claim_ids']==[]
            import pandas as pd
            persist_original_data(child,"orders",pd.DataFrame({"amount":[99]}))
            from tests.support.publication_runtime import _NativeProductModel
            child.auxiliary_llm_client=_NativeProductModel('',None,None,{},[],
                )
            request(child,"计算分支记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
            execute(child,"describe_dataset",{"name":"orders","record_count":True,"sum_columns":[]})
            current=component_snapshot(child)
            assert any(c["label"]=="记录数" and c["value"]==1 for c in current.as_dict()["claims"])
    child_context.run(verify_child)
    assert before=={p.relative_to(parent_root).as_posix():p.read_bytes() for p in parent_root.rglob("*") if p.is_file()}


def test_branch_cannot_promote_tampered_parent_answer_or_legacy_runtime(engine):
    from data_agent.session.history import branch_session,load_session,save_session
    from data_agent.agent.publication.runtime import require_writable
    loop,cfg=engine
    request(loop,"计算父会话记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    current=component_snapshot(loop);body,error=component_candidate(loop,snapshot=current,sections=_component_json.loads(draft(current)).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    ref=load_session(loop.session_id)["messages"][-1]["answer_ref"]
    (cfg.sessions_resolved/loop.session_id/ref["path"]).write_text("tampered",encoding="utf-8")
    result=branch_session(loop.session_id)
    assert not result["success"] and "source" in result["error_type"]
    save_session([{"role":"user","content":"旧咨询"},{"role":"assistant","content":"旧原始答案"}],"old_branch_parent")
    old=branch_session("old_branch_parent")
    assert old["success"] and load_session(old["session_id"])["messages"][-1]["content"]=="旧原始答案"
    with pytest.raises(ValueError):require_writable(old["session_id"])


# Retired with the independent execution permission (P1-07/09/11): a
# consultation request no longer produces a host decision that withholds
# execution, and the frozen design keeps one model loop without intent
# routing (P1-05). The product expectation that a consulting request must
# not present unrequested computation is carried by the original-question
# review and the conversation scenarios; the dispatch gate itself has no
# owner here. Named exit, not a pass.

# A navigation-only old answer becomes bindable once the author has read it completely;
# its published products then carry its identity into the Markdown rewrite (P4-11 carrier).
@pytest.mark.parametrize('case,loaded', [(case, False) for case in ('CONS-01', 'CONS-01-EN', 'CONS-02', 'CONS-02-EN')]
    + [(case, True)
       for case in ('CONS-01', 'CONS-01-EN', 'CONS-02', 'CONS-02-EN', 'CONS-03', 'CONS-04', 'CONS-05', 'INTENT-01', 'INTENT-03')])
def test_rehearsal_consultation_uses_actual_intent_loop_and_current_answer(engine, case, loaded):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient, RunTrace, _write_fixtures, P4_REQUESTS
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    if not loaded:
        loop.context.workspace.remove('orders')
        assert not loop.context.workspace.list_datasets()
    cfg.workspace_resolved.joinpath('inbox').mkdir(parents=True, exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    trace = RunTrace(cfg.workspace_resolved.parent)
    from tests.support.publication_inputs import original_file_grants
    client = ScriptedClient(trace)
    files={'INTENT-01':['F-SALES.csv'],'INTENT-03':['F-YOY.csv']}.get(case, [])
    loop.client = client
    loop.auxiliary_llm_client = client
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    if case == 'CONS-04':
        from tests.support.review_observation import observed_turn
        from tests.test_native_business_contracts import seed as _qualify_original_inputs
        _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
        seed = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True}, preparatory_calls=[('start_analysis', {'datasets': ['orders'], 'obligations': [{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}}]})])
        loop.client = loop.auxiliary_llm_client = seed
        observed_turn(loop, '计算当前记录数')
        prior = load_session(loop.session_id)['messages'][-1]['answer_ref']
        loop.client = loop.auxiliary_llm_client = client
    receipts_before = list(loop.context.analysis_state.tool_receipts)
    audit_before = sum((json.loads(line)['event'] == 'scripted_semantic_audit' for line in trace.path.read_text('utf-8').splitlines())) if trace.path.exists() else 0
    text, route, _ = P4_REQUESTS[case]
    declare_review_original(loop, original=f'【{case}】{text}')
    events = list(loop.stream_turn(f'【{case}】{text}'))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    stored = load_session(loop.session_id)
    ref = stored['messages'][-1]['answer_ref']
    answer = read_answer(loop.session_id, ref)
    assert answer['body'] == ''.join((e['text'] for e in events if e['type'] == 'text_delta'))
    roots = [r for r in answer['source_snapshot']['requirements'] if r.get('request_root') and r['text'] == f'【{case}】{text}']
    assert len(roots) == 1
    assert loop._publication_audit_used is True
    if case.startswith('CONS-'):
        # No consultation case executes anything; CONS-04's rewrite reads its original in full.
        added = [r for r in loop.context.analysis_state.tool_receipts if r not in receipts_before]
        assert [r['tool_name'] for r in added] == (['read_file'] if case == 'CONS-04' else [])
        if case == 'CONS-04':
            presentations = [r for r in answer['source_snapshot']['requirements'] if r.get('answer_style')]
            assert len(presentations) == 1 and presentations[0]['answer_style']['source_answer_id'] == prior['answer_id']
            original = read_answer(loop.session_id, prior)
            counts = [c for c in original['source_snapshot']['claims'] if c['target'].get('statistic') == 'rows']
            count, = counts
            assert count['value'] == 12 and count['scope']['dataset'] == 'orders'
            assert count in answer['source_snapshot']['claims']
            assert P4_REQUESTS[case][2] in answer['body'] and '12' in answer['body']
            assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
        elif case == 'CONS-05':
            assert not answer['source_snapshot']['claims']
            assert any((o['status'] != 'answered' for o in answer['requirement_outcomes']))
        else:
            assert answer['source_snapshot']['claims'] == [] and answer['audit_status'] == 'reviewed'
            assert all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
    elif case == 'INTENT-01':
        assert all((o['status'] == 'answered' for o in answer['requirement_outcomes']))
        assert any((c['value'] == 120 for c in answer['source_snapshot']['claims']))
    else:
        assert next((o['status'] for o in answer['requirement_outcomes'] if o['requirement_id'] == roots[0]['id'])) == 'answered'
        coverage = next((t for t in answer['render_trace'] if t['kind'] == 'request' and t['part_id'] == 'request:' + roots[0]['source_turn']))
        # The duty ledger exited: the once review accepts the coverage of the
        # whole original request; no host-fixed duty list is checked any more.
        assert coverage['disposition'] == 'accepted' and coverage['semantic_reviewed'] is True
        assert coverage['requirement_ids'] == [roots[0]['id']] and roots[0]['source_request'] == f'【{case}】{text}'
        assert P4_REQUESTS[case][2] in answer['body']
        changes = [c for c in answer['source_snapshot']['claims'] if c['target']['tool'] == 'compare_periods']
        assert any((c['value'] == 100 for c in changes)) and any((c['value'] == 120 for c in changes))
        assert any((c['value'] == 20 for c in changes))
    logged = [json.loads(line) for line in trace.path.read_text('utf-8').splitlines()]
    assert not any((e['event'] == 'forbidden_provider_transport' for e in logged))
    assert sum((e['event'] == 'scripted_semantic_audit' for e in logged)) - audit_before == 1


@pytest.mark.parametrize("marker,content,dataset,tool", [
    ("B01-DESCRIBE", "描述当前订单的记录数、amount 原值和日期范围。", "f_sales", "describe_dataset"),
    ("B02", "分析留存序列，保留未知单位和外推缺口。", "ret_a", "curve_fitting"),
    ("B05-PY", "计算当前订单记录数、amount 原值和日期范围。", "f_sales", "run_python"),
    ("B05-PY-NOROW", "计算当前订单原值和日期范围。", "f_sales", "run_python"),
    ("B01-EDGE", "按 channel 计算 amount 的 sum、count、size、nunique，保留缺失值。", "edge_sales", "transform_data"),
])
def test_rehearsal_result_requirement_binds_actual_tool_family(engine,marker,content,dataset,tool):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace,_write_fixtures
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True,exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    trace=RunTrace(cfg.workspace_resolved.parent)
    client=ScriptedClient(trace)
    from tests.support.publication_inputs import original_file_grants
    loop.client=client;loop.auxiliary_llm_client=client
    declare_review_original(loop,original=f"【{marker}】{content}")
    events=list(loop.stream_turn(f"【{marker}】{content}"))
    assert not [e for e in events if e["type"] in {"error","suspended"}],events
    answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert answer["body"]=="".join(e["text"] for e in events if e["type"]=="text_delta")
    assert [o["status"] for o in answer["requirement_outcomes"]]==["answered"]
    current=[r for r in answer['source_snapshot']['requirements'] if r.get('request_root') and r['text']==f'【{marker}】{content}']
    assert len(current)==1
    assert any(d['scope'].get('datasets')==[dataset] for r in loop.context.analysis_state.tool_receipts
               if r['tool_name']==tool for d in r.get('execution_deliveries',[]))
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    assert any(c["id"] in accepted and c["target"]["dataset"]==dataset and c["target"]["tool"]==tool for c in answer["source_snapshot"]["claims"])
    if tool=='run_python':
        programs=[c for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='run_python']
        assert programs and all(c['target'].get('completion_gap',{}).get('status')=='evidence_insufficient' for c in programs)
        program_ids={c['id'] for c in programs}
        coverage=next(t for t in answer['render_trace'] if t['kind']=='request' and current[0]['id'] in t['requirement_ids'])
        # Program output never becomes a business result: the host keeps every
        # such claim at completion_gap=evidence_insufficient (asserted above).
        # Whether displayed program output supports the request's coverage is the
        # once review's judgment; the per-duty support check exited with the
        # ledger, so the coverage row carries no host-side verdict on it.
        assert coverage['semantic_reviewed'] is True

    if marker=='B02':
        assert '10%' not in answer['body'] and '当前没有观测范围外的预测验证' in answer['body']
        assert '原始留存值单位未知，零值语义未知' in answer['body']
        # The host no longer refuses an unbound number: it names the number for
        # the one review, and that review refuses the false observation.
        assert not any(i['code']=='unbound_text_quantity' for i in answer['issues'])
        audit,=[row for row in (json.loads(line) for line in trace.path.read_text(encoding='utf-8').splitlines())
                if row['event']=='scripted_semantic_audit']
        slot,part=next((slot,part) for slot,part in audit['request']['parts'].items()
                       if part['kind']=='text' and part['text']=='已验证观察：D7 留存为 10%。')
        assert part['unbound_quantities']==['10%'] and audit['decisions'][slot]['disposition']=='gap'
        assert any(t['kind']=='text' and t['disposition']=='reject' for t in answer['render_trace'])
        points=[c for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='curve_fitting' and c['label']=='curve_fitting：points']
        assert len(points)==1 and points[0]['unit'] is None
        assert [(p['x'],p['y']) for p in points[0]['value']]==list(zip([1.,2.,3.,4.,5.,6.,7.],[.55,.42,.31,.24,.18,.13,.10]))
    if marker=='B01-EDGE':
        table,=[c for c in answer['source_snapshot']['claims'] if c['label']=='transform_data：measurement_records' and c['scope']['dataset']=='edge_sales']
        assert table['id'] in accepted and table['unit'] is None
        assert table['value']==[
            {'channel':'A','amount_sum':20.0,'amount_count':2,'amount_size':3,'amount_nunique':1,'order_id_nunique':2},
            {'channel':'B','amount_sum':5.0,'amount_count':2,'amount_size':2,'amount_nunique':2,'order_id_nunique':1},
            {'channel':'C','amount_sum':None,'amount_count':0,'amount_size':1,'amount_nunique':0,'order_id_nunique':0}]


def test_actual_python_selected_field_cannot_be_satisfied_by_container_or_metadata(engine):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.deliveries import catalogue,matches
    loop,_=engine
    request(loop,"计算日期跨度和金额原值")
    rid,result=execute(loop,"run_python",{"code":"df=get_dataset('orders')\nresult={'amount_sum':int(df['amount'].sum()),'inclusive_days':int((df['day'].max().date()-df['day'].min().date()).days)+1}\nresult",'inputs':['orders'],'outputs':[{'key':'amount_sum','kind':'measurement'},{'key':'inclusive_days','kind':'measurement'}]})
    assert result['result_data']=={'amount_sum':180,'inclusive_days':12}
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    rows=catalogue(claims)
    identities={'orders':loop.context.workspace._publication_data_identity('orders')}
    for path,expected in [(['result_data','inclusive_days'],12),(['result_data','missing_days'],None),(['stdout'],None),(['dataset_reads',0],None)]:
        key=path[-1] if isinstance(path[-1],str) else path[0]
        delivery={'id':'selected_date','kind':'measurement','scope':{'datasets':['orders'],
            'quantity':'value','parameters':{'python_output':key}}}
        selected=[c for row in rows if matches(delivery,row,identities,explicit=True)
                  for c in claims if c['id'] in row['claim_ids']]
        if expected is None:
            assert selected==[], 'Container, stdout, metadata and missing leaves cannot satisfy a declared output'
        else:
            claim,=selected
            assert claim['value']==expected
            assert claim['basis_refs'][0]['receipt_id']==rid and claim['basis_refs'][0]['result_path']==path
    amount={'id':'selected_amount','kind':'measurement','scope':{'datasets':['orders'],'quantity':'value','parameters':{'python_output':'amount_sum'}}}
    amount_rows=[row for row in rows if matches(amount,row,identities,explicit=True)]
    amount_row,=amount_rows
    claim,=[c for c in claims if c['id'] in amount_row['claim_ids']]
    assert claim['value']==180 and claim['basis_refs'][0]['result_path']==['result_data','amount_sum']
    assert claim['target']['completion_gap']['status']=='evidence_insufficient'


@pytest.mark.parametrize("path",[[],[True],[False],[-1],[1.5],[None],["x"]*17,[""]])
def test_selected_result_path_validation_is_atomic(engine,path):
    loop,_=engine
    with pytest.raises(ValueError):
        request(loop,"日期天数",{"kind":"measurement","scope":{"datasets":["orders"],"quantity":"value","result_path":path}})
    assert not loop.context.analysis_state.answer_requirements


def test_selected_python_field_rewording_retains_exact_original_receipt(engine):
    from tests.support.review_observation import observed_turn
    loop, _ = engine
    args = {'code': "result={'amount_sum':int(get_dataset('orders')['amount'].sum())}", 'inputs': ['orders'], 'outputs': [{'key': 'amount_sum', 'kind': 'measurement'}]}
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    initial = AppClient(loop, 'run_python', args)
    initial.native.product_filters = [{'kind': 'claim', 'tool': 'run_python'}]
    initial.native.review_execution_data.update(encode(value) for value in (
        {'amount_sum':180}, {'orders':{'fields':['day','amount']}},
        {'orders':{'rows':12}}, {'orders':{'row_scopes':[]}}))
    loop.client = loop.auxiliary_llm_client = initial
    observed_turn(loop, '计算金额')
    snap = loop._accepted_answer['source_snapshot']
    original = {t['ref'] for t in loop._accepted_answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert original and any((c['id'] in original and c['value'] == 180 for c in snap['claims']))
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.support.review_observation import observed_turn
    from tests.test_n2_multiturn_context import fixed_client
    cfg = engine[1]
    old_ref = load_session(loop.session_id)['messages'][-1]['answer_ref']
    old = read_answer(loop.session_id, old_ref)
    old_path = cfg.sessions_resolved / loop.session_id / old_ref['path']
    original_bytes = old_path.read_bytes()
    before_receipts = list(loop.context.analysis_state.tool_receipts)

    class FieldRewrite(NativeRewriteModel):

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                from tests.support.rewrite_author import supplied_material
                slot, = [s for s, aid in view['answer_slots'].items() if aid == old['answer_id']]
                self.material = supplied_material(view, messages, slot)
                assert self.material['answer_id'] == old['answer_id']
            return super().chat(messages, system=system, tools=tools, **kwargs)
    author = FieldRewrite()
    author.review_execution_data.update(encode(value) for value in (
        {'amount_sum':180}, {'orders':{'fields':['day','amount']}},
        {'orders':{'rows':12}}, {'orders':{'row_scopes':[]}}))
    declare_review_original(author, original='计算金额')
    sdk = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author, sdk)
    observed_turn(loop, '只保留金额原值重述')
    latest = read_answer(loop.session_id, load_session(loop.session_id)['messages'][-1]['answer_ref'])
    selected = {t['ref'] for t in latest['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert selected == original
    assert {c['id']: c['basis_refs'] for c in latest['source_snapshot']['claims'] if c['id'] in selected} == {c['id']: c['basis_refs'] for c in old['source_snapshot']['claims'] if c['id'] in original}
    assert [c['value'] for c in latest['source_snapshot']['claims'] if c['id'] in selected] == [180]
    assert author.material['body'] == old['body'] and author.material['answer_id'] == old['answer_id']
    # Nothing was computed again: the only new receipt is the complete read of the old answer.
    receipts = loop.context.analysis_state.tool_receipts
    assert [r for r in receipts if r not in before_receipts and r['tool_name'] == 'read_file'] == [
        r for r in receipts if r not in before_receipts]
    assert len(receipts) == len(before_receipts) + 1
    assert old_path.read_bytes() == original_bytes and read_answer(loop.session_id, old_ref) == old
    styles = {r['id'] for r in latest['source_snapshot']['requirements'] if r.get('answer_style')}
    assert styles and all((o['status'] == 'answered' for o in latest['requirement_outcomes'] if o['requirement_id'] in styles))
    assert loop.context.publication_read.rewrite_material['outcomes'] == old['requirement_outcomes']


def test_inferred_trend_rehearsal_uses_current_hypothesis_plan_across_reload(engine,monkeypatch):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace,_write_fixtures
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True,exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    prompts=["分析 hyp 当前 amount 竞争假设和描述性趋势，保留原测量和错误目标拒绝边界。","更新版本后保留旧关系的失效边界。","重新分析当前版本的 amount 竞争假设和描述性趋势。"]
    operations=[['tool_search','load_data','start_analysis','propose_hypotheses','analyze_time_series','compare_periods'],
                ['tool_search','reload_data','replace_current_analysis_source'],
                ['tool_search','continue_analysis','propose_hypotheses','analyze_time_series','compare_periods']]
    client=ScriptedClient(RunTrace(cfg.workspace_resolved.parent))
    from tests.support.publication_inputs import original_file_grants
    loop.client=loop.auxiliary_llm_client=client
    identities=[];owners=[];originals=[]
    for index,content in enumerate(prompts):
        declare_review_original(loop,original='【B04-INFER】'+content)
        events=list(loop.stream_turn('【B04-INFER】'+content))
        assert not [e for e in events if e['type'] in {'error','suspended'}],events
        state=loop.context.analysis_state;identity=loop.context.workspace.get_data_identity('hyp');identities.append(identity)
        reference=load_session(loop.session_id)['messages'][-1]['answer_ref'];accepted=read_answer(loop.session_id,reference);originals.append((reference,accepted))
        owners.append(next(r['business_context']['owner_id'] for r in accepted['source_snapshot']['requirements'] if r.get('business_context')))
        relations=[p for p in accepted['render_trace'] if p['kind']=='hypothesis']
        assert relations and all(p['relation']==['supported','unresolved','refuted'][index] for p in relations)
        if index!=1:
            from data_agent.agent.publication.facts import load_receipt_result
            receipt=next(r for r in reversed(state.tool_receipts) if r['tool_name']=='analyze_time_series')
            actual=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
            assert actual['parameters']['value_col']=='amount' and actual['parameters']['date_col']=='date'
            assert all(p['data_identities']['hyp']==identity for c in accepted['source_snapshot']['claims'] if c['basis_refs'][0]['receipt_id']==receipt['id'] for p in c['basis_refs'])
    assert len(set(owners))==1 and identities[0]!=identities[1] and identities[1]==identities[2]
    assert len([r for r in state.tool_receipts if r['tool_name']=='analyze_time_series'])==2
    assert not state.evidence_records
    assert all(read_answer(loop.session_id,reference)==answer for reference,answer in originals)


@pytest.mark.parametrize("fmt",["csv","json","excel"])
def test_actual_data_export_binds_immutable_current_download_and_not_analysis(engine,fmt):
    from pathlib import Path
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    loop,cfg=engine
    request(loop,"只导出当前表",{'kind': 'artifact', 'scope': {'datasets': ['orders']}})
    _,result=execute(loop,"export_data",{"name":"orders","path":"output/current."+{"excel":"xlsx"}.get(fmt,fmt),"fmt":fmt})
    assert result["shape"]=={"rows":12,"columns":2}
    file=cfg.sessions_resolved.parent/result["artifact_path"]
    assert file.is_file() and "sha256:"+hashlib.sha256(file.read_bytes()).hexdigest()==result["sha256"]
    values=pd.read_csv(file) if fmt=="csv" else pd.read_json(file) if fmt=="json" else pd.read_excel(file)
    assert len(values)==12 and values["amount"].sum()==180
    snap=component_snapshot(loop);assert snap.as_dict()["requirements"][0]["artifact_ids"]
    host=snap.as_dict();raw=encode({"schema":CURRENT_ANSWER_SCHEMA,"sections":[{"requirement_ids":[host["requirements"][0]["id"]],"parts":[{"kind":"artifact","ref":a["id"]} for a in host["artifacts"]]}]})
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(raw).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert answer["requirement_outcomes"][0]["status"]=="answered"
    download=create_app().test_client().get("/api/files/"+result["artifact_path"])
    assert download.status_code==200 and download.data==file.read_bytes()
    Path(result["destination"]).write_text("overwritten working export",encoding="utf-8")
    assert read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])["body"]==body
    assert [r["tool_name"] for r in loop.context.analysis_state.tool_receipts]==["export_data"]


@pytest.mark.parametrize("fault",["other_session","traversal","missing_dataset","tampered_download","changed_source"])
def test_data_export_failure_cannot_grant_current_delivery(engine,fault):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine
    if fault in {'other_session','traversal','missing_dataset'}:
        args={'name':'missing' if fault=='missing_dataset' else 'orders',
            'path':'sessions/other/output/data.csv' if fault=='other_session' else '../escape.csv' if fault=='traversal' else 'output/current.csv'}
        from tests.support.publication_runtime import native_method_result
        result=native_method_result(loop,'export_data',args)
        structured=result.data or json.loads(result.summary)
        assert 'error' in structured
        before=list(loop.context.analysis_state.tool_receipts)
        assert not loop._record_turn_tool_result('export_data',result.summary,args,'export-rejected',structured)
        assert loop.context.analysis_state.tool_receipts==before
        assert not committed_answer_refs(loop.session_id)
        return
    seed(loop)
    original='只导出当前表';args={'name':'orders','path':'output/current.csv'}
    model=_NativeProductModel(original,'orders','export_data',args,[],
        product_filters=[{'kind':'artifact','tool':'export_data','dataset':'orders'}]
        )
    loop.client=loop.auxiliary_llm_client=model
    def change_before_commit(loop,message,body):
        assert len(loop._accepted_answer['artifact_refs'])==1
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='export_data')
        result=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
        if fault=='tampered_download':
            path=cfg.sessions_resolved.parent/result['artifact_path']
            assert path.is_file()
            path.write_text('tampered',encoding='utf-8')
        else:
            import pandas as pd
            path,=list((cfg.sessions_resolved/loop.session_id/'data').glob('orders.*'))
            previous=path.read_bytes();changed=pd.DataFrame({'amount':[99]})
            if path.suffix=='.parquet':changed.to_parquet(path,index=False)
            else:changed.to_pickle(path)
            assert path.read_bytes()!=previous
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    assert len(records)==1,records
    record,=records
    if record['error']:
        assert record['before'].messages==record['after'].messages
        assert not committed_answer_refs(loop.session_id)
    else:
        saved=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
        assert not saved['artifact_refs'] and all(o['status']!='answered' for o in saved['requirement_outcomes'])
        assert 'tampered' not in saved['body'] and '99' not in saved['body']


def test_independent_data_exports_keep_unchanged_file_after_other_source_changes(engine):
    import pandas as pd
    from tests.test_native_business_contracts import seed
    from tests.support.slice3_publication import _joint_trust_original
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    _joint_trust_original(loop,'second',pd.DataFrame({'amount':[5,9]}))
    loop.context.workspace.persist_dataset(loop.session_id,'second')
    loop.context.workspace.save_meta(loop.session_id)
    original='分别导出orders和second当前两张表，分别保留原表全部记录。'
    actions=[('start_analysis',{'datasets':['orders','second']}),
        ('export_data',{'name':'orders','path':'output/first.csv'}),
        ('export_data',{'name':'second','path':'output/second.csv'})]
    model=_NativeProductModel(original,None,None,None,[],actions,expected_root_kind='result',
        product_filters=[{'kind':'artifact','tool':'export_data'}]
        )
    loop.client=loop.auxiliary_llm_client=model
    def change_before_commit(loop,message,body):
        assert len(loop._accepted_answer['artifact_refs'])==2
        path,=list((cfg.sessions_resolved/loop.session_id/'data').glob('orders.*'))
        previous=path.read_bytes();changed=pd.DataFrame({'amount':[99]})
        if path.suffix=='.parquet':changed.to_parquet(path,index=False)
        else:changed.to_pickle(path)
        assert path.read_bytes()!=previous
    with observe_commit(change_before_commit) as records:
        result=observed_turn(loop,original)
    assert len(records)==1 and records[0]['error'] is None,records
    saved=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
    assert result.content==saved['body'] and all(o['status']=='partial' for o in saved['requirement_outcomes'])
    artifact,=saved['artifact_refs']
    assert artifact['target']['dataset']=='second'
    raw=(cfg.sessions_resolved/loop.session_id/artifact['path']).read_bytes()
    import hashlib,io
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==artifact['sha256']
    assert pd.read_csv(io.BytesIO(raw))['amount'].tolist()==[5,9]
    assert artifact['path'] in saved['body']
    removed={a['path'] for a in records[0]['candidate']['artifact_refs'] if a['target']['dataset']=='orders'}
    assert all(path not in saved['body'] for path in removed)
    assert len(model.audit_requests)==1


def test_export_only_rehearsal_uses_current_intent_and_no_analysis(engine):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace,_write_fixtures,P4_REQUESTS
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    import csv
    loop,cfg=engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True,exist_ok=True);_write_fixtures(cfg.workspace_resolved.parent)
    original="【INTENT-02】"+P4_REQUESTS["INTENT-02"][0]
    client=ScriptedClient(RunTrace(cfg.workspace_resolved.parent))
    from tests.support.publication_inputs import original_file_grants
    loop.client=loop.auxiliary_llm_client=client
    actual_sdk=[];original_next=client._next
    def observed_next(marker,messages,system=None,tools=None):
        offered=json.loads(json.dumps(tools))
        response=original_next(marker,messages,system,tools)
        actual_sdk.append({'offered':offered,'calls':[{'id':c.id,'name':c.name,
            'arguments':json.loads(json.dumps(c.arguments))} for c in response.tool_calls]})
        return response
    client._next=observed_next
    declare_review_original(loop,original="【INTENT-02】"+P4_REQUESTS["INTENT-02"][0])
    events=list(loop.stream_turn("【INTENT-02】"+P4_REQUESTS["INTENT-02"][0]))
    assert not [e for e in events if e["type"] in {"error","suspended"}],events
    roots=[r for r in loop.context.analysis_state.answer_requirements if r.get('request_root') and r.get('original_text')=='【INTENT-02】'+P4_REQUESTS['INTENT-02'][0]]
    assert len(roots)==1
    receipts=loop.context.analysis_state.tool_receipts
    # load_data is offered directly under the host grant, so the only discovery
    # this author needs is for the not-yet-offered export tool.
    assert [r['tool_name'] for r in receipts]==['tool_search','load_data','start_analysis','export_data']
    assert [r['arguments'] for r in receipts]==[
        {'keyword':'导出csv'}, {'source':'F-SALES.csv','name':'f_sales'}, {'datasets':['f_sales']},
        {'name':'f_sales','path':'output/current.csv','fmt':'csv'}]
    calls=[c for row in actual_sdk for c in row['calls'] if c['name']!='submit_answer']
    assert [(c['name'],c['arguments']) for c in calls]==[(r['tool_name'],r['arguments']) for r in receipts]
    assert all(c['name'] in {(t.get('function') or t)['name'] for t in row['offered']} for row in actual_sdk for c in row['calls'])
    stored=load_session(loop.session_id)
    paired=[m for m in stored['messages'] if m.get('role')=='tool']
    assert len(calls)==len(paired)==4 and [c['id'] for c in calls]==[m['tool_call_id'] for m in paired]
    assert [c['name'] for c in calls]==[m['name'] for m in paired]
    export_rounds=[(i,row) for i,row in enumerate(actual_sdk) if any(c['name']=='export_data' for c in row['calls'])]
    assert len(export_rounds)==1
    i,export_round=export_rounds[0]
    assert i>0 and actual_sdk[0]['calls'][0]['name']=='tool_search' and actual_sdk[0]['calls'][0]['arguments']=={'keyword':'导出csv'}
    assert 'export_data' not in {(t.get('function') or t)['name'] for t in actual_sdk[0]['offered']}
    discovery,=[r for r in receipts if r['tool_name']=='tool_search' and r['arguments']=={'keyword':'导出csv'}]
    discovered=json.loads((cfg.sessions_resolved/loop.session_id/discovery['detail_ref']['path']).read_text(encoding='utf-8'))
    offered_export=next((t.get('function') or t) for t in export_round['offered'] if (t.get('function') or t)['name']=='export_data')
    assert offered_export['parameters']==registry.get('export_data').argument_schema()
    assert 'tool_parameters' not in next(t for t in discovered['tools'] if t['name']=='export_data')
    from tests.support.publication_inputs import verified_dispatch_original
    export_receipt,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='export_data']
    binding,_=verified_dispatch_original(loop,export_receipt)
    assert binding['method']=='export_data' and binding['method_parameters']==registry.get(binding['method']).effective_arguments(export_receipt['arguments'])
    assert loop.context.turn_state.tool_calls==4 and loop.context.turn_state.budget.max_tool_calls==130
    trace=[json.loads(line) for line in client.trace.path.read_text(encoding='utf-8').splitlines()]
    answer=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert answer["source_snapshot"]["artifacts"] and answer["requirement_outcomes"][0]["status"]=="answered"
    assert answer['audit_status']=='reviewed'
    artifact=answer['source_snapshot']['artifacts'][0]
    assert len(answer['source_snapshot']['artifacts'])==1 and artifact['target']['tool']=='export_data'
    assert artifact['target']['parameters']=={'name':'f_sales','path':'output/current.csv','fmt':'csv'}
    raw=(cfg.sessions_resolved/loop.session_id/artifact['path']).read_bytes()
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==artifact['sha256']
    assert raw==(cfg.sessions_resolved/loop.session_id/'output/current.csv').read_bytes()
    rows=list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
    assert len(rows)==12 and sum(int(r['amount']) for r in rows)==120
