"""Source-free duties use the current request and actual effects, without a data plan."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel
from data_agent.agent.operation_contracts import operation_spec


@pytest.mark.parametrize('failed', [False, True])
def test_source_free_task_effect_is_required_without_terminal_selection(engine, monkeypatch, failed):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.task_manager import task_manager
    from data_agent.agent.analysis_state import load_analysis_state
    loop, _ = engine
    original='只创建本会话待办：检查交付材料。不读取或分析任何数据。'
    args={'subject':'检查交付材料'}
    start={'datasets':[], 'obligations':[{'kind':'operation','action_index':1}]}
    plan=deepcopy(loop.context.analysis_state.analysis_plan)
    if failed:
        def fail(*args, **kwargs):
            raise OSError('named task write fault')
        monkeypatch.setattr(task_manager, 'create', fail)
    author=_NativeProductModel(original, '', 'task_create', args, [], [('start_analysis',start)],
        product_filters=[], expected_root_kind='operation', review_proposals=[
            dict(kind='operation', scope=dict(operation=operation_spec('task_create', args)))])
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    state=loop.context.analysis_state
    roots=[r for r in state.answer_requirements if r.get('request_root')]
    assert len(roots)==1 and roots[0]['source_data_identities']=={}
    assert roots[0]['local_analysis_binding']=={} and state.analysis_plan==plan
    assert len(roots[0]['request_obligations'])==1
    origin=roots[0]['request_obligations'][0]
    assert origin['delivery']['scope'].keys()=={'operation'}
    assert origin['delivery']['scope']['operation']['action']=='task_create'
    assert original[origin['source']['start']:origin['source']['end']]==original
    assert len(author.authorization_requests)==1
    assert not any(r['tool_name'] in {'load_data','describe_dataset','run_python'} for r in state.tool_receipts)
    assert len([r for r in state.tool_receipts if r['tool_name']=='task_create'])==int(not failed)
    answer=read_answer(loop.session_id,state.accepted_answers[-1]) if state.accepted_answers else None
    if failed:
        assert not answer or not any(r['status']=='answered' for r in answer['requirement_outcomes'])
        assert any(event['type'] in {'tool_issue','error','tool_result'} for event in events)
    if not failed:
        assert answer is not None, events
        assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
        assert '检查交付材料' in answer['body']
        task,=[t for t in task_manager.list_all() if t.get('session_id')==loop.session_id and t['subject']=='检查交付材料']
        assert not task.get('plan_id') and len(task['instance_id'])==32
    # Cold persistence carries the same normalized original, never a fake dataset.
    cold=load_analysis_state(loop.session_id)
    persisted,=[r for r in cold.answer_requirements if r.get('request_root')]
    assert persisted['request_obligations']==roots[0]['request_obligations']
    if answer:assert read_answer(loop.session_id,state.accepted_answers[-1])==answer


@pytest.mark.parametrize('name,arguments,obligations', [
    ('task_create', {'subject':'unused'}, None),
    ('task_create', {'subject':'unused'}, [{'kind':'explanation','scope':{'datasets':['orders']}}]),
    ('load_data', {'source':'inbox.csv','name':'orders'}, [{'kind':'operation','action_index':0}]),
    ('describe_dataset', {'name':'orders'}, [{'kind':'operation','action_index':0}]),
])
def test_empty_sources_never_admit_missing_meaning_or_data_operations(engine, name, arguments, obligations):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_requirements import bind_proposed_analysis_obligations
    from tests.support.publication_runtime import prepare_original_request
    loop, _=engine
    root=prepare_original_request(loop,'只创建待办，不读取或分析数据。')
    before=deepcopy(loop.context.analysis_state.__dict__)
    with pytest.raises(ContractError):
        bind_proposed_analysis_obligations(loop,root,{'datasets':[], 'obligations':obligations},
            proposed_calls=[{'id':'actual_proposed','name':name,'arguments':arguments}])
    assert loop.context.analysis_state.__dict__==before


def test_same_c14_batch_can_reference_one_actual_instance_twice_with_original_defaults(engine):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.session.task_manager import task_manager
    loop,_=engine
    original='创建待办检查材料，先设置负责人和零值摘要，再清空负责人并标为完成；保留已有摘要，不读取数据。'
    ref={'producer_index':1,'result_path':['task','id']}
    changes=[{'task_id':ref,'owner':'worker','result_summary':0},
             {'task_id':ref,'owner':'','result_summary':None,'status':'completed'}]
    raw_updates=json.dumps(changes)
    start={'datasets':[],'obligations':[{'kind':'operation','action_index':index} for index in (1,2)]}
    author=_NativeProductModel(original,'','task_update',{'updates':raw_updates},[],
        [('start_analysis',start),('task_create',{'subject':'检查材料'})],
        product_filters=[],expected_root_kind='operation', review_proposals=[
            dict(kind='operation', scope=dict(operation=operation_spec('task_create', {'subject':'检查材料'}))),
            dict(kind='operation', scope=dict(operation=operation_spec('task_update', {'updates':raw_updates})))])
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    state=loop.context.analysis_state
    created,=[r for r in state.tool_receipts if r['tool_name']=='task_create']
    updated,=[r for r in state.tool_receipts if r['tool_name']=='task_update']
    assert created['arguments']=={'subject':'检查材料'}
    assert len(author.authorization_requests)==1
    bindings=updated['task_result_bindings']
    assert len(bindings)==2 and len({b['producer_receipt_id'] for b in bindings})==1
    assert {tuple(b['argument_path']) for b in bindings}=={('updates',0,'task_id'),('updates',1,'task_id')}
    result=load_receipt_result(session_id=loop.session_id,receipt_id=updated['id'],operation=True)[2]
    assert [row['owner'] for row in result['tasks']]==['worker','']
    assert [row['result_summary'] for row in result['tasks']]==[0,0]
    first,last=result['tasks']
    assert first['instance_id']==last['instance_id']==task_manager.get(last['id'])['instance_id']
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=updated['id'])
    assert not effect.get('completion_gap')
    assert effect['object']['identity']['ids']==[last['id']]
    assert effect['object']['identity']['tasks'][0]['status']=='completed'
    assert effect['details']['tasks']==result['tasks']
    assert state.accepted_answers,events
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(r['status']=='answered' for r in answer['requirement_outcomes'])
    # The authored JSON text itself is untouched by host argument restoration.
    assert raw_updates==json.dumps(changes) and changes[0]['task_id']==ref
