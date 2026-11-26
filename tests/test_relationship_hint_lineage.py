from data_agent.llm.client import ToolCall
"""Actual selected readers retain raw-copy and target-specific hint boundaries."""
import pandas as pd
from data_agent.tools.registry import registry
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data,read_original_frame
from tests.support.publication_runtime import native_operation_request,native_tool_receipt
from tests.support.execution_authorization import authorize_existing_request


def test_automatic_hints_do_not_treat_raw_copy_as_independent_source(engine):
    loop,_=engine
    source=pd.DataFrame({'user_id':[1,2,3],'amount':[5.,6.,7.]})
    persist_original_data(loop,'source',source)
    persist_original_data(loop,'orders',pd.DataFrame({'user_id':[1,2,2],'revenue':[10.,20.,30.]}))
    native_operation_request(loop,'从source保全原列创建analysis副本并解释其候选；本轮不读取orders。',['transform_data','interpret_dataset'])
    methods=['transform_data','interpret_dataset'];domains=sorted({registry.get(n).execution_domain for n in methods})
    author=authorize_existing_request(loop,proposed=[ToolCall('source_copy','transform_data',{'name':'source','operation':'select','columns':['user_id','amount'],'save_as':'analysis'})],permitted=methods,business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':domains,'fields':None,'row_scope':None,'allow_derived':True} for _source_name in ['source']],
        'operations':domains,
        'parameter_limits':[],
        'files':[],
        'method_limits':[{'operation':d,'methods':[n for n in methods if registry.get(n).execution_domain==d]} for d in domains],
        'answer_refs':[],
        'output_limits':[]})
    made,result=native_tool_receipt(loop,'registry','transform_data',{'name':'source','operation':'select','columns':['user_id','amount'],'save_as':'analysis'})
    assert made and result['dataset']=='analysis'
    rid,result=native_tool_receipt(loop,'registry','interpret_dataset',{'name':'analysis'})
    assert rid and not result['cross_dataset_hints'] and result['dataset_reads']==['analysis']
    assert len(author.requests)==1
    native_operation_request(loop,'解释analysis与明确选定orders的实际共享user_id候选关系，保原副本血缘，不据线索确认关联键。',['interpret_dataset'])
    rid,result=native_tool_receipt(loop,'registry','interpret_dataset',{'name':'analysis'})
    assert rid
    assert {hint['other_dataset'] for hint in result['cross_dataset_hints']}=={'orders'}
    reasons=[item['reason'] for item in result['suggested_analyses'] if '关联分析' in item['direction']]
    assert reasons and all('先审计' in reason for reason in reasons)
    pd.testing.assert_frame_equal(read_original_frame(loop,'source'),source)
    pd.testing.assert_frame_equal(read_original_frame(loop,'analysis'),source)


def test_unrelated_peer_pair_is_not_reported_as_target_relationship(engine):
    loop,_=engine
    for name,frame in [('target',pd.DataFrame({'amount':[5.,6.,7.]})),('orders',pd.DataFrame({'user_id':[1,2,3]})),('visits',pd.DataFrame({'user_id':[1,2,2]}))]:
        persist_original_data(loop,name,frame)
    native_operation_request(loop,'解释target的候选关系，核明确选定orders和visits；两peer之间的共享user_id不成为target的关系。',['interpret_dataset'])
    rid,result=native_tool_receipt(loop,'registry','interpret_dataset',{'name':'target'})
    assert rid and not result['cross_dataset_hints']
    assert set(result['dataset_reads'])=={'target','orders','visits'}
