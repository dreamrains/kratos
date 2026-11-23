"""Actual source inventory and explicit user scope; automatic relationships retired."""
from copy import deepcopy
from functools import wraps
import hashlib
import json

import pandas as pd
import pytest

from data_agent.agent.data_bundle import stable_file_id
from data_agent.tools import data_io
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import load_original_input,read_original_frame
from tests.support.publication_runtime import native_operation_request,native_tool_receipt


def test_stable_file_id_uses_basename_not_absolute_path():
    assert stable_file_id(r"D:\tmp\orders.xlsx", "orders") == stable_file_id("orders.xlsx", "orders")


def test_stable_file_id_is_deterministic_and_dataset_sensitive():
    same = stable_file_id("orders.xlsx", "orders")

    assert same == stable_file_id("orders.xlsx", "orders")
    assert same != stable_file_id("orders.xlsx", "flow")
    assert same.startswith("file_")


def _source(loop,cfg,filename,dataset,frame):
    path=cfg.workspace_resolved/'inbox'/filename;path.parent.mkdir(parents=True,exist_ok=True)
    if path.suffix=='.xlsx':frame.to_excel(path,index=False)
    else:frame.to_csv(path,index=False)
    original=path.read_bytes();rid,result=load_original_input(loop,path,dataset)
    assert rid and result['status']=='loaded',result
    assert path.read_bytes()==original
    return path,original


@pytest.mark.parametrize('original,history_name,latest_name,allowed',[
    ('only analyze the latest uploaded file','orders.xlsx','latest.xlsx',('latest',)),
    ('compare the latest file with historical orders','orders.xlsx','latest.xlsx',('orders','latest')),
    ('只分析最新文件和历史文件对比','历史订单.xlsx','最新订单.xlsx',('orders','latest')),
    ('only analyze the latest file and compare it with historical orders','orders.xlsx','latest.xlsx',('orders','latest')),
    ('only use the latest file, not previous exports','orders.xlsx','latest.xlsx',('latest',)),
    ('only latest, not previous','orders.xlsx','latest.xlsx',('latest',)),
])
def test_original_latest_and_comparison_requests_use_the_one_explicit_source_scope(engine,monkeypatch,original,history_name,latest_name,allowed):
    from data_agent.session.workspace import Workspace
    from data_agent.tools.registry import registry,EXECUTION_DOMAINS
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    loop,cfg=engine;loop._reset_turn_tracking();loop.context.workspace=Workspace()
    historical,_=_source(loop,cfg,history_name,'orders',pd.DataFrame({'user_id':[1,2],'amount':[2,5]}))
    latest,_=_source(loop,cfg,latest_name,'latest',pd.DataFrame({'user_id':[1,2],'amount':[12,45]}))
    before={p:p.read_bytes() for p in (historical,latest)}
    entered=[];definition=registry.get('describe_dataset');producer=definition.func
    @wraps(producer)
    def observe(*args,**kwargs):
        entered.append(kwargs.get('name',args[0] if args else None))
        return producer(*args,**kwargs)
    monkeypatch.setattr(definition,'func',observe)
    native_operation_request(loop,original,['describe_dataset'])
    scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':[EXECUTION_DOMAINS['describe_dataset']],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in list(allowed)],
        'operations':[EXECUTION_DOMAINS['describe_dataset']],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
    author=authorize_existing_request(loop,permitted=('describe_dataset',),business_scope=scope,
        proposed=[ToolCall('chosen-source','describe_dataset',{'name':'latest','record_count':True,'sum_columns':['amount']})])
    for name,total in [('latest',57),('orders',7)]:
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':name,'record_count':True,'sum_columns':['amount']})
        if name in allowed:
            assert rid and result['shape']['rows']==2,result
            assert next(c for c in result['field_statistics'] if c['name']=='amount')['stats']['sum']==total
        else:
            assert not rid and result['code']=='execution_not_authorized',result
    assert entered==['latest']+(['orders'] if 'orders' in allowed else [])
    assert len(author.requests)==1 and author.requests[0]['current_request']['text']==original
    assert all(p.read_bytes()==raw for p,raw in before.items())
    assert not loop.context.analysis_state.pending_confirmations
    assert not loop.context.analysis_state.file_relationships


def test_current_catalogue_preserves_original_twenty_rows_five_columns_and_filename(engine):
    loop,cfg=engine
    path,raw=_source(loop,cfg,'latest.xlsx','latest_dataset',pd.DataFrame({str(i):range(20) for i in range(5)}))
    profile=next(r for r in loop.context.analysis_state.data_pool if r['dataset']=='latest_dataset')
    assert profile['filename']=='latest.xlsx' and profile['row_count']==20 and profile['column_count']==5
    native_operation_request(loop,'列出当前已载入表的实际行列元信息。',['list_data'])
    rid,result=native_tool_receipt(loop,'registry','list_data',{})
    assert rid and result['datasets']['latest_dataset']['rows']==20 and result['datasets']['latest_dataset']['columns']==5,result
    assert path.read_bytes()==raw


def test_loaded_dataset_registers_current_source_profile_and_active_inventory(engine):
    loop,cfg=engine
    path,raw=_source(loop,cfg,'orders.csv','selected_orders',pd.DataFrame({'user_id':[1,2],
        'paid_at':['2026-04-01','2026-04-02'],'amount':[12,45]}))
    state=loop.context.analysis_state
    profile=next(r for r in state.data_pool if r['dataset']=='selected_orders')
    assert profile['dataset_contract_id']==next(c['id'] for c in state.dataset_contracts if c['dataset']=='selected_orders')
    identity=loop.context.workspace._publication_data_identity('selected_orders')
    assert profile['source_fingerprint']==identity['source_fingerprint']
    assert profile['source_fingerprint'].startswith('sha256:')
    assert any(o.get('file_sha256')=='sha256:'+hashlib.sha256(raw).hexdigest() for o in identity['source_origins'])
    assert profile['source_path']==str(path.resolve())
    assert state.active_bundle_id and state.active_bundle()['dataset_names']==['selected_orders']
    assert not state.file_relationships and 'relationship_status' not in state.active_bundle()


def test_new_input_preserves_current_inventory_and_an_independent_existing_confirmation(engine):
    loop,cfg=engine;state=loop.context.analysis_state
    state.add_data_pool_file({'file_id':'file_unrelated','filename':'game.xlsx','dataset':'game'})
    state.add_data_pool_file({'file_id':'file_orders','filename':'orders.xlsx','dataset':'orders'})
    state.set_active_bundle({'bundle_id':'bundle_orders','file_ids':['file_orders'],'dataset_names':['orders'],'version':1})
    state.add_confirmation({'id':'confirm_method','confirmation_type':'method_confirmation','question':'Which method?','status':'pending'})
    confirmation=deepcopy(state.pending_confirmations)
    _source(loop,cfg,'activity.xlsx','activity',pd.DataFrame({'user_id':[1,2],'event_time':['2026-01-01','2026-01-02'],'amount':[12,45]}))
    newest=next(r for r in state.data_pool if r['dataset']=='activity')
    assert set(state.active_bundle()['file_ids'])=={'file_orders',newest['file_id']}
    assert 'file_unrelated' not in state.active_bundle()['file_ids']
    assert state.pending_confirmations==confirmation and not state.file_relationships
    assert state.active_bundle()['version']==2


def test_registering_the_same_exact_source_twice_has_no_second_inventory_or_persistence_effect(engine):
    loop,cfg=engine;path,_=_source(loop,cfg,'orders.csv','selected_orders',pd.DataFrame({'order_id':[1,2],'amount':[12,45]}))
    state=loop.context.analysis_state;profile=next(r for r in state.data_pool if r['dataset']=='selected_orders')
    contract={'id':profile['dataset_contract_id'],'field_roles':{'ids':profile['key_fields'],'date':profile['time_fields']},'time_range':profile['time_range']}
    before=deepcopy(state.to_dict());root=cfg.sessions_resolved/loop.session_id
    originals={p:p.read_bytes() for p in root.rglob('*') if p.is_file()}
    for _ in range(2):data_io._register_loaded_data_bundle(state=state,session_id=loop.session_id,path=path,
        dataset='selected_orders',df=read_original_frame(loop,'selected_orders'),contract=contract)
    assert state.to_dict()==before
    assert {p:p.read_bytes() for p in root.rglob('*') if p.is_file()}==originals
    assert len(state.data_pool)==1 and not state.file_relationships


def test_actual_input_rolls_back_namespace_and_inventory_when_the_trust_producer_fails(engine,monkeypatch):
    loop,cfg=engine;state=loop.context.analysis_state
    original=read_original_frame(loop,'orders');identity=loop.context.workspace._publication_data_identity('orders')
    pool=deepcopy(state.data_pool);bundles=deepcopy(state.dataset_bundles);active=state.active_bundle_id;entered=[]
    path=cfg.workspace_resolved/'inbox'/'failure.csv';path.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'user_id':[1,2],'amount':[12,45]}).to_csv(path,index=False);raw=path.read_bytes()
    def fail(**kwargs):entered.append(kwargs['dataset']);raise RuntimeError('boom')
    monkeypatch.setattr(data_io,'_record_trust_workflow',fail)
    rid,result=load_original_input(loop,path,'incoming_orders')
    assert not rid and result['error_type']=='data_load_error',result
    assert entered==['incoming_orders'] and path.read_bytes()==raw
    assert state.data_pool==pool and state.dataset_bundles==bundles and state.active_bundle_id==active
    assert not loop.context.workspace._publication_data_identity('incoming_orders')
    assert loop.context.workspace._publication_data_identity('orders')==identity
    pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),original)
