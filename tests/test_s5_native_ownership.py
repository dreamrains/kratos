"""Host answer ownership across actual SDK input, tool execution and publication."""
import json
import zipfile
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_publication_audit_view import host_reviews


def test_diag14_original_parent_child_selection_is_not_repaired_into_native_input(engine):
    from jsonschema import Draft7Validator
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.turns import terminal_tool_definition
    from tests.test_s5_whole_answer_contract import NS

    with zipfile.ZipFile('artifacts/s5-native-diagnostic14-r2/closed-run.zip') as archive:
        request = json.loads(archive.read('provider-requests/0002-request.json'))
        chunks = json.loads(archive.read('provider-requests/0002-response.json'))
    def obj(v):
        return NS(**{k:obj(w) for k,w in v.items()}) if isinstance(v,dict) else [obj(w) for w in v] if isinstance(v,list) else v
    client = LLMClient(model_id='private/diag14-original-replay', max_tokens=65536,
        transport=lambda **_:iter(obj(chunks)), request_policy=ONE_SHOT)
    response = list(client.stream_chat_structured(messages=request['messages'][1:],
        system=request['messages'][0]['content'],tools=[t['function'] for t in request['tools']]))[-1].response
    call, = response.tool_calls
    old = next(t['function']['parameters'] for t in request['tools'] if t['function']['name']==call.name)
    Draft7Validator(old).validate(call.arguments)
    system = request['messages'][0]['content']
    view = json.JSONDecoder().raw_decode(system[system.index('{"artifacts":'):])[0]
    offered = {r['id'] for r in view['execution_targets']}
    assert len(offered)==2
    assert len(call.arguments['content'])==3
    assert all(set(part['goal_refs'])==offered for part in call.arguments['content'])
    # Internal target selection is retired, rather than widening/repairing it.
    native = terminal_tool_definition(engine[0])['parameters']
    assert 'goal_refs' not in native['properties']['content']['items']['properties']
    assert list(Draft7Validator(native).iter_errors(call.arguments))
    assert all('goal_refs' in p for p in call.arguments['content'])  # original untouched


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
    loop.context.workspace.add('orders',pd.DataFrame({'amount':[10]*12}))
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    original = '请计算记录数与amount总额，并给出证据限制。'
    transport = M05Transport(fault='split_calls', original_calculation=original)
    loop.client = LLMClient(model_id='private/ownership-offline',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    def run(text):
        return list(loop.stream_turn(text)) if streaming else loop.run_turn_structured(text)
    run(original)
    state = loop.context.analysis_state
    first = read_answer(loop.session_id,state.accepted_answers[-1])
    root, = [r for r in state.answer_requirements if r.get('request_root')]
    children = [r for r in state.answer_requirements if r.get('parent_request_id')==root['id']]
    assert not children and len(state.answer_requirements)==1
    computed=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert all(root['id'] in r['requirement_ids'] for r in computed)
    assert {'rows','sum'}<={d['scope'].get('quantity') for r in computed for d in r['execution_deliveries']}
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts)==2
    assert all(o['status']=='answered' for o in first['requirement_outcomes'])
    reviewed = transport.audit_requests[0]
    assert {p['text'] for p in reviewed['parts'].values() if p['kind']=='text'}=={p['text'] for p in FIRST_CONTENT}
    assert all(p['requirement_ids']==[root['id']] for p in host_reviews[0]['parts'] if p['kind']=='text')
    for view in transport.main_views:
        assert not {'execution_targets','prior_goals','requirements','open_content'} & view.keys()
        from tests.support.publication_runtime import public_request_original
        assert public_request_original(view)[1] == original
        assert 'goal_refs' not in view['request_source'] and 'id' not in view['request_source']
    assert {p['text'] for p in FIRST_CONTENT} <= {p['rendered_text'] for p in first['render_trace'] if p.get('kind')=='text' and p['disposition']=='accepted'}
    run('面向业务负责人表达，保持数字、范围与重要限制。')
    assert len(state.accepted_answers)==2
    assert len(transport.authorization_requests)==len(transport.audit_requests)==len(host_reviews)==2
    second = read_answer(loop.session_id,state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in second['requirement_outcomes'])
    baseline, = {r['answer_baseline']['answer_id']: r['answer_baseline']
                  for r in host_reviews[1]['requirements'] if r.get('answer_baseline')}.values()
    assert baseline['answer_id'] == first['answer_id']
    assert read_answer(loop.session_id, baseline['answer_ref']) == first
    assert {p['text'] for p in BUSINESS_CONTENT} <= {p['rendered_text'] for p in second['render_trace'] if p.get('kind')=='text' and p['disposition']=='accepted'}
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


def test_original_diag14_binding_is_rejected_before_review_without_reference_repair(engine):
    from types import SimpleNamespace as NS
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.m05_transport import M05Transport

    with zipfile.ZipFile('artifacts/s5-native-diagnostic14-r2/closed-run.zip') as archive:
        original = json.loads(archive.read('sessions/82700a40e2f4/analyses/answer_e9edfd3f17b294b34b2ed413.json'))
    submitted = json.loads(original['submission_trace']['raw_arguments'])
    loop, _ = engine
    loop.context.workspace.add('orders',pd.DataFrame({'amount':[10]*12}))
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    replay = M05Transport()
    def transport(**kwargs):
        response = replay(**kwargs)
        calls = response.choices[0].message.tool_calls
        if calls and calls[0].function.name=='submit_answer':
            return NS(choices=[NS(message=NS(content='',tool_calls=[NS(id='original-diag14',function=NS(
                name='submit_answer',arguments=json.dumps(submitted,ensure_ascii=False)))]),finish_reason='tool_calls')])
        return response
    loop.client = LLMClient(model_id='private/unchanged-original',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    loop.run_turn_structured('计算当前记录数与amount总额并说明限制。')
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id,state.accepted_answers[-1])
    assert len(answer['issues'])==3
    assert [i['submitted_part'] for i in answer['issues']]==submitted['content']
    assert all(i['code']=='typed_terminal_schema' for i in answer['issues'])
    assert not any(p['kind']=='text' for p in replay.audit_requests[0]['parts'])
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert len(state.answer_requirements)==1 and state.answer_requirements[0]['request_root']
    assert sum(r['tool_name']=='describe_dataset' for r in state.tool_receipts)==1
