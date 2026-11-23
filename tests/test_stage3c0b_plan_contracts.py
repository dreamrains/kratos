"""Original delivery and bounded-reader witnesses, without an execution plan."""
from copy import deepcopy
import pandas as pd
import pytest

from jsonschema import Draft7Validator
from data_agent.agent.delivery_contracts import delivery_schema,normalize_delivery
from data_agent.agent.publication.contracts import ContractError
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import native_operation_request,native_tool_receipt
from tests.support.plan_inputs import declare_goal_deliveries
from tests.support.component_drafts import component_snapshot
from tests.support.publication_inputs import persist_original_data


def test_all_six_original_chart_deliveries_survive_without_any_result(engine):
    loop,_=engine
    root=native_operation_request(loop,'保留 orders 的六个独立图表，任何未到达项仍需明确列出。',['create_chart'])
    needs=[(root['id'],'chart',{'datasets':['orders'],'parameters':{'chart_type':kind}})
        for kind in ('line','bar','scatter','box','histogram','pie')]
    declared=declare_goal_deliveries(loop,needs)
    before=deepcopy(loop.context.analysis_state.answer_requirements)
    host=component_snapshot(loop).as_dict()
    req=next(r for r in host['requirements'] if r['id']==root['id'])
    assert len(declared)==len({d['id'] for d in declared})==6
    assert len(req['required_delivery_contracts'])==len(req['pending_deliveries'])==6
    assert loop.context.analysis_state.answer_requirements==before
    assert not loop.context.analysis_state.tool_receipts
    assert all(not any(key in d for key in ('claim_ids','completed')) for d in declared)


@pytest.mark.parametrize('scope',[
    {'datasets':['orders'],'quantity':'median'},
    {'datasets':['orders'],'quantity':'mean','parameters':{'periods':3}},
    {'datasets':['orders'],'quantity':'mean','parameters':{'window_days':'seven'}},
    {'datasets':['orders'],'quantity':'mean','surprise':True},
])
def test_public_schema_and_host_reject_the_same_invalid_business_scope(scope):
    declaration={'requirement_id':'rq_mean','kind':'measurement','label':'Amount mean','scope':scope}
    original=deepcopy(declaration)
    assert list(Draft7Validator(delivery_schema()).iter_errors(declaration))
    with pytest.raises(ContractError):normalize_delivery(declaration)
    assert declaration==original


@pytest.mark.parametrize('kind',['measurement','table','series','fit','forecast','scenario','hypothesis','chart','artifact','knowledge','interpretation','limitation','conditional_action'])
def test_each_original_delivery_kind_has_the_same_public_and_host_structure(kind):
    scope={'datasets':['orders']}
    if kind=='measurement':scope.update(metrics=['amount'],quantity='mean')
    declaration={'requirement_id':'rq_original','kind':kind,'label':'Original obligation','scope':scope}
    original=deepcopy(declaration)
    assert not list(Draft7Validator(delivery_schema()).iter_errors(declaration))
    normalized=normalize_delivery(declaration)
    assert {k:v for k,v in normalized.items() if k!='id'}==declaration==original
    assert normalized==normalize_delivery(deepcopy(declaration))


def test_invalid_later_delivery_does_not_mutate_original_and_repair_has_stable_identity():
    deliveries=[
        {'requirement_id':'rq_original','kind':'measurement','label':'Rows','scope':{'datasets':['orders'],'quantity':'rows'}},
        {'requirement_id':'rq_original','kind':'measurement','label':'Mean amount','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'median'}},
    ]
    before=deepcopy(deliveries)
    first=normalize_delivery(deliveries[0])
    with pytest.raises(ContractError):normalize_delivery(deliveries[1])
    assert deliveries==before and normalize_delivery(deliveries[0])==first
    deliveries[1]['scope']['quantity']='mean'
    repaired=[normalize_delivery(d) for d in deliveries]
    assert [{k:v for k,v in d.items() if k!='id'} for d in repaired]==deliveries
    assert len({d['id'] for d in repaired})==2
    assert repaired==[normalize_delivery(deepcopy(d)) for d in deliveries]


def authorize_program(loop,inputs):
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import FixedAuthorizationClient
    native_operation_request(loop,'只允许逐一读取明确命名输入并返回完整原结果；不允许隐藏读源。',['run_python'])
    permission={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['python'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in list(inputs)],
        'operations':['python'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
    author=FixedAuthorizationClient(permitted='all',business_scope=permission)
    loop.auxiliary_llm_client=author
    code="result={'first':int(len(get_dataset("+repr(inputs[0])+")))}"
    authorize_once(loop,proposed=[ToolCall('first','run_python',{'code':code,'inputs':inputs[:1],
        'outputs':[{'key':'first','kind':'measurement'}]})])
    return author


@pytest.mark.parametrize('count',[1,4,16])
def test_explicit_bounded_program_inputs_bind_every_actual_source(engine,count):
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_binding
    loop,_=engine
    names=['source_'+str(i) for i in range(count)]
    for i,name in enumerate(names):
        persist_original_data(loop,name,pd.DataFrame({'value':[i]}))
    expected={name:1 for name in names}
    identities={name:loop.context.workspace._publication_data_identity(name) for name in names}
    author=authorize_program(loop,names)
    code="result={'counts':{"+','.join(repr(name)+':int(len(get_dataset('+repr(name)+')))' for name in names)+"}}"
    args={'code':code,'inputs':names,'outputs':[{'key':'counts','kind':'table'}]}
    rid,result=native_tool_receipt(loop,'automatic','run_python',args)
    assert rid and 'error' not in result,result
    raw=load_receipt_result(session_id=loop.session_id,receipt_id=rid)[2]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    assert raw['result_data']=={'counts':expected}
    assert set(raw['dataset_reads'])==set(raw['inputs'])==set(names)
    assert load_execution_binding(loop.context,receipt)['input_data_identities']==identities
    assert raw['replay']['code']==code and len(author.requests)==1


@pytest.mark.parametrize('fault',['too_many','duplicate','hidden_reader'])
def test_program_rejects_unbounded_duplicate_and_hidden_inputs_at_actual_contract(engine,fault):
    loop,_=engine
    persist_original_data(loop,'secret',pd.DataFrame({'token':[9876]}))
    author=authorize_program(loop,['orders'])
    args={'code':"result={'rows':int(len(get_dataset('orders')))}",'inputs':['orders'],
        'outputs':[{'key':'rows','kind':'measurement'}]}
    if fault=='too_many':args['inputs']=['source_'+str(i) for i in range(17)]
    elif fault=='duplicate':args['inputs']=['orders','orders']
    else:args['code']="result={'rows':int(len(get_dataset('secret')))}"
    before=deepcopy(loop.context.analysis_state.tool_receipts)
    rid,error=native_tool_receipt(loop,'automatic','run_python',args)
    assert not rid and error.get('error'),error
    assert error['code']==('sandbox_execution_error' if fault=='hidden_reader' else 'invalid_tool_arguments'),error
    if fault=='hidden_reader':assert 'dataset_outside_current_task_scope' in error['error']
    assert error['phase']==('execution' if fault=='hidden_reader' else 'admission')
    assert loop.context.analysis_state.tool_receipts==before
    assert len(author.requests)==1
