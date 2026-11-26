from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_inputs import persist_original_data, read_original_frame
"""Host answer ownership across actual SDK input, tool execution and publication."""
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_publication_audit_view import host_reviews




@pytest.mark.parametrize('streaming',[False,True])
def test_native_terminal_has_one_host_owner_with_multiple_real_children_and_rewrite(engine, streaming, monkeypatch, host_reviews):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.m05_transport import M05Transport, FIRST_CONTENT, BUSINESS_CONTENT
    # diag14 used knowledge for the factual summary, which is a public native
    # content type. It must reach the same review, not fail a hidden goal type.
    import tests.support.m05_transport as replay
    monkeypatch.setattr(replay,'FIRST_CONTENT',[dict(p,purpose='knowledge') if i==0 else dict(p) for i,p in enumerate(FIRST_CONTENT)])

    loop, _ = engine
    from tests.support.publication_inputs import load_original_input
    source=engine[1].workspace_resolved/'inbox'/'m05-original.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(b'amount\n'+b'10\n'*12)
    loaded,input_result=load_original_input(loop,source,'orders',action='reload_data')
    assert loaded and input_result['status']=='loaded',input_result
    original = '请计算记录数与amount总额，并给出证据限制。'
    transport = M05Transport(fault='split_calls', original_calculation=original)
    loop.client = LLMClient(model_id='private/ownership-offline',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    def run(text):
        return list(loop.stream_turn(text)) if streaming else loop.run_turn_structured(text)
    run(original)
    state = loop.context.analysis_state
    first = read_answer(loop.session_id,state.accepted_answers[-1])
    root, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text']==original]
    children = [r for r in state.answer_requirements if r.get('parent_request_id')==root['id']]
    assert not children and len([r for r in state.answer_requirements if r['source_message_ref']==root['source_message_ref']])==1
    computed=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert all(root['id'] in r['requirement_ids'] for r in computed)
    assert {'rows','sum'}<={d['scope'].get('quantity') for r in computed for d in r['execution_deliveries']}
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts)==2
    assert all(o['status']=='answered' for o in first['requirement_outcomes'])
    reviewed = transport.audit_requests[0]
    assert {p['text'] for p in reviewed['parts'].values() if p['kind']=='text'}=={p['text'] for p in FIRST_CONTENT}
    assert all(p['requirement_ids']==[root['id']] for p in host_reviews[0]['parts'] if p['kind']=='text')
    for view, messages in zip(transport.main_views, transport.main_messages, strict=True):
        assert not {'execution_targets','prior_goals','requirements','open_content'} & view.keys()
        from tests.support.publication_runtime import public_request_original
        assert public_request_original(view, messages)[1] == original
        assert 'goal_refs' not in view['request_source'] and 'id' not in view['request_source']
    assert {p['text'] for p in FIRST_CONTENT} <= {span_text(first, p) for p in first['render_trace'] if p.get('kind')=='text' and p['disposition']=='accepted'}
    run('面向业务负责人表达，保持数字、范围与重要限制。')
    assert len(state.accepted_answers)==2
    assert len(transport.authorization_requests)==len(transport.audit_requests)==len(host_reviews)==2
    second = read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in second['requirement_outcomes'])
    baseline, = {r['answer_baseline']['answer_id']: r['answer_baseline']
                  for r in host_reviews[1]['requirements'] if r.get('answer_baseline')}.values()
    assert baseline['answer_id'] == first['answer_id']
    assert read_answer(loop.session_id, baseline['answer_ref']) == first
    assert {p['text'] for p in BUSINESS_CONTENT} <= {span_text(second, p) for p in second['render_trace'] if p.get('kind')=='text' and p['disposition']=='accepted'}
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts)==2


@pytest.mark.parametrize('fault',['missing','ambiguous','withdrawn','foreign'])
def test_answer_owner_cannot_be_guessed_from_children_or_another_request(engine, fault):
    from data_agent.agent.publication.turns import answer_owner
    roots = [dict(id='root',request_root=True,source_turn='current',withdrawn=False,claim_ids=['fact'])]
    if fault=='missing': roots=[]
    if fault=='ambiguous': roots.append(dict(roots[0],id='duplicate'))
    if fault=='withdrawn': roots[0]['withdrawn']=True
    if fault=='foreign': roots[0]['source_turn']='another-request'
    roots.append(dict(id='child',source_turn='current',withdrawn=False,claim_ids=['fact']))
    with pytest.raises(ValueError):answer_owner(roots,'current')




@pytest.mark.parametrize('streaming',[False,True])
def test_synthetic_legacy_target_fields_are_refused_per_part_after_real_sdk_production(engine, monkeypatch, streaming):
    """New synthetic input, not recovered diag14 natural prose or old UUIDs."""
    from copy import deepcopy
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.m05_transport import M05Transport, FIRST_CONTENT
    from tests.test_unknown_first_answer_review import _ordinary_sdk_response
    from tests.support.sdk_roundtrip import observe_roundtrips

    original='计算当前记录数与amount总额并说明限制。'
    submitted={'content':[dict(p,goal_refs=['synthetic_old_parent','synthetic_old_child']) for p in FIRST_CONTENT]}
    untouched=deepcopy(submitted['content'])
    loop,_=engine
    from tests.support.publication_inputs import load_original_input
    source=engine[1].workspace_resolved/'inbox'/'m05-original.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(b'amount\n'+b'10\n'*12)
    loaded,input_result=load_original_input(loop,source,'orders',action='reload_data')
    assert loaded and input_result['status']=='loaded',input_result
    replay=M05Transport(original_calculation=original)
    repair_requests=[]
    def author(**kwargs):
        definition=next((t['function']['parameters'] for t in kwargs.get('tools',[])
                         if 'repair_of' in t['function']['parameters'].get('properties',{})),None)
        if definition:
            repair_requests.append(json.loads(kwargs['messages'][-1]['content']))
            # Current envelope, deliberately duplicated part selection: the
            # original three rejects must survive the one exhausted B.
            args={'repair_of':definition['properties']['repair_of']['const'],'replacements':[
                {'part_id':'content:0','content':{'purpose':'limitation','text':'合成负例保留未修复状态。'}} for _ in range(3)]}
            return _ordinary_sdk_response('submit_answer',args,stream=kwargs.get('stream',False))
        raw=replay(**kwargs)
        if replay.calls[-1]['role']=='main' and replay.calls[-1]['tools']==['submit_answer']:
            submitted['products']=[slot for slot,row in model_product_slots(replay.main_views[-1]).items()
                if row.get('target',{}).get('statistic') in {'rows','sum'}]
            assert len(submitted['products'])==2
            return _ordinary_sdk_response('submit_answer',submitted,stream=kwargs.get('stream',False))
        return raw
    transport,rows=observe_roundtrips(monkeypatch,author)
    loop.client=LLMClient(model_id='private/synthetic-legacy-field-negative',max_tokens=65536,
                          transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    if streaming:list(loop.stream_turn(original))
    else:loop.run_turn_structured(original)
    state=loop.context.analysis_state
    assert state.accepted_answers, loop.messages[-1].get('content')
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert submitted['content']==untouched
    assert len(state.accepted_answers)==len(replay.authorization_requests)==len(replay.audit_requests)==1
    assert len(repair_requests)==1
    assert [p['submitted_part'] for p in repair_requests[0]['repair']['parts']]==submitted['content']
    assert len(answer['issues'])==3
    assert [i['submitted_part'] for i in answer['issues']]==submitted['content']
    assert all(i['code']=='typed_terminal_schema' for i in answer['issues'])
    assert not any(p['kind']=='text' for p in replay.audit_requests[0]['parts'].values())
    assert all(p['text'] not in answer['body'] for p in submitted['content'])
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert '12 条' in answer['body'] and '120（单位未知）' in answer['body']
    current,=[r for r in state.answer_requirements if r['original_text']==original]
    assert current['request_root'] and not any(r.get('parent_request_id')==current['id'] for r in state.answer_requirements)
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts)==1
    assert all(row['decoded'] for row in rows)
    refused=[row for row in rows if row['schema_errors']]
    assert len(refused)==1
    assert json.loads(next(iter(refused[0]['wire_calls'].values()))['arguments'])==submitted
    for row in rows:
        for tool in row['request'].get('tools',[]):
            if tool['function']['name']=='submit_answer':
                assert 'goal_refs' not in json.dumps(tool['function']['parameters'])
    assert all(not {'execution_targets','prior_goals','requirements','open_content'} & view.keys()
               for view in replay.main_views)
