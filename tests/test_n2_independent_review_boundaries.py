"""Independent legal near-misses for the sealed 38dd6ed readiness claims."""
from tests.support.publication_runtime import declare_review_original
from types import SimpleNamespace as NS
from pathlib import Path
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('identifier',['H1','order_17','R2'])
def test_original_object_identifier_is_not_a_measurement_or_completion(identifier):
    from data_agent.agent.publication.live_review import quantity_atoms
    request={'claims':[],'requirements':[{'id':'original','claim_ids':[],'source_request':f'检验 {identifier} 并显示当前状态'}]}
    part={'part_id':'content:0','kind':'text','text':f'{identifier}没有已登记的完整命题和可核证据，未完成检验。',
          'claim_refs':[],'requirement_ids':['original']}
    assert quantity_atoms(request,part)==[]
    assert [a['literal'] for a in quantity_atoms(request,dict(part,text=part['text']+' 结果为18.2%。'))]==['18.2%']
    assert [a['literal'] for a in quantity_atoms(request,dict(part,text='另一个H9的结果为18.2%。'))]==['9','18.2%']


def test_long_legal_review_reserve_counts_native_tokens_separately_from_bytes(engine,monkeypatch,tmp_path):
    from data_agent.agent.publication.live_review import output_reserve
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.review_contract import MAX_AUDIT_BYTES
    from data_agent.llm.client import LLMClient
    from tokenizers import Tokenizer
    _,cfg=engine
    tokenizer=Path('artifacts/n2-publication-simplification-20261110-r5/tokenizer-inspection/zai-org--GLM-5.3/tokenizer.json').resolve()
    monkeypatch.setattr(cfg,'model_tokenizer',str(tokenizer))
    client=LLMClient(model_id='openai/glm-5.3',max_tokens=65536)
    view={'parts':{f'part_{i}':{'kind':'text','text':'汉'*10250} for i in range(2)}}
    sample={'command':'submit_review','decisions':{slot:{'disposition':'fix','reason':'收紧本段边界。',
        'fixed_text':part['text']+' 仅限当前证据。'} for slot,part in view['parts'].items()}}
    encoded=encode(sample)
    native_tokens=len(Tokenizer.from_file(str(tokenizer)).encode(encoded).ids)
    assert len(encoded.encode('utf-8'))<MAX_AUDIT_BYTES
    assert native_tokens+5000<65536
    reserved=output_reserve(view,client)
    assert native_tokens+5000<=reserved<=65536
    assert client.max_tokens==65536
    (tmp_path/'byte-token-counterexample.json').write_text(json.dumps({'bytes':len(encoded.encode('utf-8')),
        'native_tokens':native_tokens,'reserved_tokens':reserved},indent=2),'utf-8')


@pytest.mark.parametrize('returned',['measurement','boolean','non_json'])
@pytest.mark.parametrize('changed',[False,True])
def test_python_output_correction_never_skips_post_execution_source_check(engine,monkeypatch,returned,changed):
    import data_agent.tools.sandbox as sandbox
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.source_units import external_source_write
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[1]}))
    actual_workspace=sandbox.workspace
    probes=[]
    def identity(name):
        probes.append(name)
        return actual_workspace.get_data_identity(name)
    monkeypatch.setattr(sandbox,'workspace',NS(get_data_identity=identity,get=actual_workspace.get))
    data={'value':True if returned=='boolean' else 1}
    status='unsupported' if returned=='non_json' else 'available'
    def isolated(*args):
        if changed:external_source_write(loop,'orders',pd.DataFrame({'amount':[2]}),restore=True)
        return '',repr(data),data,status,['orders']
    monkeypatch.setattr(sandbox,'_execute_isolated',isolated)
    _,result=native_tool_receipt(loop,'direct','run_python',{
        'code':"df=get_dataset('orders'); result={'value':1}",
        'inputs':['orders'],'outputs':[{'key':'value','kind':'measurement'}]})
    if changed:
        assert result.get('error_type')=='sandbox_source_version_changed'
        assert result.get('recoverability')!='correct_proposal'
    elif returned!='measurement':
        assert result['recoverability']=='correct_proposal'
        assert result['code']==('sandbox_output_type' if returned=='boolean' else 'sandbox_result_json')
    else:
        assert 'error' not in result
    assert len(probes)>=3


def test_same_method_progress_correlates_source_calls_without_copying_private_parameters(engine):
    from data_agent.llm.client import ToolCall
    loop,_=engine
    events=[]
    goal='完整原问不应重复到每张卡'
    for method in ('compare_periods','create_chart'):
        for number in range(1,7):
            source=f'M03-source-{number}'
            args={'name':source,'metrics':['amount']} if method=='compare_periods' else {'data':source,'x_col':'date','y_col':'amount'}
            call=ToolCall('original_'+str(number)+method,method,args)
            original=json.dumps(args,sort_keys=True)
            event=loop._tool_progress_event(call,number)
            assert set(event)=={'type','tool_call_id','name','round','progress_label'}
            assert event['type']=='tool_call' and event['tool_call_id']==call.id
            assert event['name']==method and event['round']==number
            assert json.dumps(call.arguments,sort_keys=True)==original
            assert source in original and 'amount' in original
            assert goal not in event['progress_label']
            events.append((event['name'],event['tool_call_id']))
    assert len(set(events))==12


@pytest.mark.parametrize('streaming', [False, True])
def test_ordinary_consultation_preserves_general_numeric_knowledge(engine, streaming):
    from tests.support.publication_runtime import AppClient
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, authorization_permissions='none')
    author.native.content = 'p值取值范围为0到1；它不能直接解释为假设为真的概率。'
    loop.client = loop.auxiliary_llm_client = author
    if streaming:
        declare_review_original(loop, original='p值的取值范围是什么？')
        events = list(loop.stream_turn('p值的取值范围是什么？'))
        assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
        body = ''.join((e['text'] for e in events if e['type'] == 'text_delta'))
    else:
        declare_review_original(loop, original='p值的取值范围是什么？')
        body = loop.run_turn_structured('p值的取值范围是什么？').content
    assert body == author.native.content
    stored = load_session(loop.session_id)
    answer = read_answer(loop.session_id, stored['messages'][-1]['answer_ref'])
    assert answer['body'] == body and answer['audit_status'] == 'reviewed'
    assert not answer['source_snapshot']['claims'] and (not answer['source_snapshot']['data_identities'])
    assert author.called == 2 and len(author.native.audit_requests) == 1 and (not author.native.authorization_requests)
    assert not author.native.calls
