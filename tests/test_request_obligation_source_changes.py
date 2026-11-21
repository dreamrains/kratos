"""Pure component witnesses for effective revisions; no receipt or permission is forged."""
from copy import deepcopy

import pytest


@pytest.mark.parametrize('replacement', ['orders','replacement'])
def test_actual_source_change_rebinds_result_duty_but_never_reauthors_old_task_action(replacement):
    from data_agent.agent.analysis_plan_contracts import normalize_delivery
    from data_agent.agent.request_requirements import _project_request_obligations
    origin={'source':{'start':0,'end':10},'kind':'result','delivery':normalize_delivery({
        'requirement_id':'root','kind':'measurement','label':'amount sum',
        'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}})}
    old={'version_id':'old','fingerprint':'old-fingerprint'}
    new={'version_id':'new','fingerprint':'new-fingerprint'}
    task={'source':{'start':10,'end':20},'kind':'operation','action_call_id':'original_create',
        'delivery':{'id':'historical_action','kind':'operation','scope':{'operation':{
            'action':'task_create','arguments':{'subject':'keep original action'}}}}}
    raw=[{'id':'root','request_root':True,'source_message_ref':'original','source_history_revision':1,
        'business_requirement_id':'root','request_obligations':[origin,task],
        'local_analysis_binding_version':6,'local_analysis_sources':{'orders':old},
        'local_analysis_binding':{'orders':{'filename':'orders.csv','measurements':[]}},
        'business_changes':[{'operation':'replace_source','data':'orders','replacement':replacement,
            'old_identity':old,'new_identity':new,'source_message_ref':'change'}]},
        {'id':'change','request_root':True,'source_message_ref':'change','source_history_revision':2}]
    before=deepcopy(raw)
    projected=_project_request_obligations(deepcopy(raw))[0]
    result,operation=projected['request_obligations']
    assert result['delivery']['scope']=={'datasets':[replacement],'metrics':['amount'],'quantity':'sum'}
    assert projected['local_analysis_sources']=={replacement:new}
    assert set(projected['local_analysis_binding'])=={replacement}
    assert operation==task and raw==before


def test_effective_withdrawal_keeps_the_uncovered_metric_sibling_and_new_independent_request():
    from data_agent.agent.analysis_plan_contracts import normalize_delivery
    from data_agent.agent.request_requirements import _project_request_obligations
    delivery=normalize_delivery({'requirement_id':'root','kind':'measurement','label':'two original sums',
        'scope':{'datasets':['orders'],'metrics':['amount','cost'],'quantity':'sum'}})
    raw=[{'id':'root','request_root':True,'source_message_ref':'original','source_history_revision':1,
        'business_requirement_id':'root','request_obligations':[{'source':{'start':0,'end':20},
            'kind':'result','delivery':delivery}],
        'business_changes':[{'operation':'withdraw','source_message_ref':'change',
            'scope':{'datasets':['orders'],'metrics':['cost'],'quantity':'sum'}}]},
        {'id':'change','request_root':True,'source_message_ref':'change','source_history_revision':2},
        {'id':'independent','request_root':True,'source_message_ref':'later','source_history_revision':3,
         'business_requirement_id':'root','request_obligations':[{'source':{'start':0,'end':20},
             'kind':'result','delivery':deepcopy(delivery)}]}]
    projected=_project_request_obligations(deepcopy(raw))
    assert projected[0]['request_obligations'][0]['delivery']['scope']['metrics']==['amount']
    assert projected[2]['request_obligations']==raw[2]['request_obligations']
