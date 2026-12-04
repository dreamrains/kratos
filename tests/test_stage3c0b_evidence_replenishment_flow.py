
from data_agent.session.history import committed_answer_refs
from tests.support.publication_inputs import persist_original_data
"""Original replenishment numbers and missing-member isolation on actual receipts."""
import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.component_drafts import component_snapshot
from tests.support.publication_runtime import native_operation_request,native_tool_receipt
from tests.support.plan_inputs import declare_goal_deliveries


def prepare(loop,*,missing_retention=False):
    from data_agent.tools.data_io import _record_trust_workflow
    persist_original_data(loop,'orders',pd.DataFrame({'revenue_per_user':[12.5]*24}))
    if missing_retention:
        persist_original_data(loop,'retention',pd.DataFrame({'unrelated':[.2]*24}))
    names=['orders','retention'] if missing_retention else ['orders']
    for name in names:
        frame=loop.context.workspace.get(name)
        loop.context.workspace.persist_dataset(loop.session_id,name)
        _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset=name,
            df=frame,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    loop.context.workspace.save_meta(loop.session_id)
    root=native_operation_request(loop,'补算orders的revenue_per_user均值；'+('同时保留尚缺的retention day7_retention均值。' if missing_retention else '结果必须来自原始24行。'),['describe_dataset'])
    needs=[{'kind':'measurement','label':'revenue_per_user mean',
        'scope':{'datasets':['orders'],'metrics':['revenue_per_user'],'quantity':'mean'}}]
    if missing_retention:needs.append({'kind':'measurement','label':'missing day7_retention mean',
        'scope':{'datasets':['retention'],'metrics':['day7_retention'],'quantity':'mean'}})
    declare_goal_deliveries(loop,[(root['id'],need['kind'],need['scope']) for need in needs])
    return root


def test_actual_replenishment_keeps_24_row_mean_and_does_not_publish_itself(engine):
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    root=prepare(loop)
    rid,result=native_tool_receipt(loop,'automatic','describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':['revenue_per_user']})
    assert rid and 'error' not in result,result
    raw=load_receipt_result(session_id=loop.session_id,receipt_id=rid)[2]
    field=next(f for f in raw['field_statistics'] if f['name']=='revenue_per_user')
    assert raw['shape']['rows']==24 and field['stats']['mean']==12.5
    host=component_snapshot(loop).as_dict()
    req=next(r for r in host['requirements'] if r['id']==root['id'])
    assert any(c['value']==12.5 and c['id'] in req['claim_ids'] for c in host['claims'])
    assert not committed_answer_refs(loop.session_id)
    assert not hasattr(loop.context.analysis_state,'analysis_plan')


def test_replenishment_failure_isolates_only_the_missing_claim(engine):
    loop,_=engine
    root=prepare(loop,missing_retention=True)
    rid,result=native_tool_receipt(loop,'automatic','describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':['revenue_per_user']})
    assert rid and 'error' not in result,result
    failed,error=native_tool_receipt(loop,'automatic','describe_dataset',
        {'name':'retention','sum_columns':['day7_retention']})
    assert not failed and error.get('error'),error
    assert not any(r['tool_name']=='describe_dataset' and r['arguments']['name']=='retention'
        for r in loop.context.analysis_state.tool_receipts)
    host=component_snapshot(loop).as_dict()
    req=next(r for r in host['requirements'] if r['id']==root['id'])
    assert any(c['value']==12.5 and c['id'] in req['claim_ids'] for c in host['claims'])
    assert any(d['datasets']==['retention'] and d['status']=='not_computed' for d in req['pending_deliveries'])
    assert not any(d['datasets']==['orders'] and d['kind']=='measurement' for d in req['pending_deliveries'])
    assert {c['scope']['dataset'] for c in host['claims']}=={'orders'}
    assert not committed_answer_refs(loop.session_id)
