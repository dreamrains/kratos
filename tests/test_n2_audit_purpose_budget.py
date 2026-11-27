"""Capture real dispatch parameters without Provider; observe, never invent quality."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('purpose',['main','context_compaction','execution_authorization','publication_review'])
def test_actual_glm_request_parameters_are_purpose_scoped(engine,purpose,tmp_path):
    from data_agent.llm.client import LLMClient,bind_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    calls=[]
    def transport(**kwargs):
        calls.append(deepcopy({k:v for k,v in kwargs.items() if k not in {'api_key','api_base'}}))
        return NS(choices=[NS(message=NS(content='{}',tool_calls=[]),finish_reason='stop')],
            usage={'prompt_tokens':100,'completion_tokens':20,'completion_tokens_details':{'reasoning_tokens':7}})
    client=LLMClient(model_id='openai/glm-5.3',max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    with bind_request_purpose(purpose):
        response=client.chat_once([{'role':'user','content':'本地参数捕获。'}],response_format={'type':'json_object'})
    assert len(calls)==1 and calls[0]['num_retries']==0
    assert response.reasoning_tokens==7 and response.request_purpose==purpose
    assert 'reasoning_effort' not in calls[0]
    if purpose=='publication_review':
        assert calls[0]['extra_body']=={'thinking':{'type':'enabled'},'reasoning_effort':'low'}
    else:
        assert 'extra_body' not in calls[0]
    assert client.max_tokens==65536
    (tmp_path/'request.json').write_text(json.dumps(calls,ensure_ascii=False),'utf-8')


def test_glm_audit_fields_reach_the_openai_compatible_http_body(engine):
    import httpx
    from litellm import completion
    from openai import OpenAI

    from data_agent.llm.client import LLMClient, bind_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT

    base = 'https://open.bigmodel.cn/api/paas/v4'
    sent = []

    def respond(request):
        sent.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={
            'id': 'local-audit', 'object': 'chat.completion', 'created': 1, 'model': 'glm-5.3',
            'choices': [{'index': 0, 'finish_reason': 'stop',
                         'message': {'role': 'assistant', 'content': '{}'}}],
        })

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        sdk = OpenAI(api_key='offline', base_url=base, http_client=http, max_retries=0)
        client = LLMClient(model_id='openai/glm-5.3', api_base=base, api_key='offline',
                           max_tokens=65536, request_policy=ONE_SHOT,
                           transport=lambda **kwargs: completion(**kwargs, client=sdk))
        with bind_request_purpose('publication_review'):
            response = client.chat_once([{'role': 'user', 'content': '核查公开答复。'}],
                                        response_format={'type': 'json_object'}, max_tokens=16384)

    assert response.text == '{}'
    (url, body), = sent
    assert url == base + '/chat/completions'
    assert body['model'] == 'glm-5.3' and body['max_tokens'] == 16384
    assert body['thinking'] == {'type': 'enabled'} and body['reasoning_effort'] == 'low'
    assert body['response_format'] == {'type': 'json_object'}


def test_long_legal_return_capacity_is_reserved_before_dispatch_without_raising_original_cap(engine,monkeypatch):
    from data_agent.agent.publication.live_review import output_reserve
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import RequestCapacityError
    _,cfg=engine
    monkeypatch.setattr(cfg,'model_tokenizer',str(Path('artifacts/n2-publication-simplification-20261110-r5/tokenizer-inspection/zai-org--GLM-5.3/tokenizer.json').resolve()))
    client=LLMClient(model_id='openai/glm-5.3',max_tokens=65536)
    short={'parts':{'part_0':{'kind':'text','text':'有据解释保留。'}}}
    long={'parts':{f'part_{i}':{'kind':'text','text':'汉'*10250} for i in range(2)}}
    assert output_reserve(short,client)==16384
    assert 16384<output_reserve(long,client)<=65536
    client.max_tokens=4096
    assert output_reserve(short,client)==4096
    with pytest.raises(RequestCapacityError):output_reserve(long,client)
    assert client.max_tokens==4096


def test_real_r4_fix_scope_is_observed_with_original_bytes_and_unknown_quality(tmp_path):
    from tests.test_n2_registry_result_chain import original
    from data_agent.agent.publication.live_review import fix_scope
    from data_agent.llm.client import Response
    raw=original('provider-requests/0006-response.json')
    view=json.loads(json.loads(original('provider-requests/0006-request.json'))['messages'][-1]['content'])
    response=Response(text=json.loads(raw)['choices'][0]['message']['content'])
    metrics=fix_scope(view,response)
    assert metrics['text_parts']==5 and metrics['fix_parts']==4
    assert metrics['changed_original_ratio']>0 and metrics['inserted_ratio']>0
    assert all(r['before_chars']>0 and r['after_chars']>0 for r in metrics['parts'])
    (tmp_path/'r4-fix-scope.json').write_text(json.dumps(dict(metrics=metrics,
        independent_quality='not inferred from edit size',original_response_sha256=__import__('hashlib').sha256(raw).hexdigest()),ensure_ascii=False),'utf-8')


def test_host_numeric_issue_uses_original_B_before_narrow_actual_audit(engine,tmp_path):
    from tests.test_native_business_contracts import seed
    from tests.test_n2_responsibility_repair import RepairMain,GOOD,FIXED
    from tests.test_n2_request_delivery import RemainingReview
    from tests.test_llm_app_transport import RawTransport
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    loop,_=engine;seed(loop)
    main=RepairMain('fixed', authorization_permissions='all')
    main.terminal_content[1]={'purpose':'limitation','text':'未获证明的金额为9999。'}
    review=RemainingReview(authorization_permissions='all')
    class Capture(RawTransport):
        def __call__(self,**kwargs):
            self.payloads.append(deepcopy({k:v for k,v in kwargs.items() if k not in {'api_key','api_base'}}))
            return super().__call__(**kwargs)
    raw=Capture(review,'none');raw.payloads=[]
    loop.client=main
    loop.auxiliary_llm_client=LLMClient(model_id='openai/glm-5.3',max_tokens=65536,timeout=900,
        transport=raw,request_policy=ONE_SHOT)
    review.review_originals.add('报告orders记录数，并说明解释和边界。')
    review.review_texts.update([GOOD,FIXED])
    declare_review_original(loop,original='报告orders记录数，并说明解释和边界。')
    loop.run_turn_structured('报告orders记录数，并说明解释和边界。')
    answer=loop._accepted_answer
    assert answer and GOOD in answer['body'] and FIXED in answer['body'] and '9999' not in answer['body']
    assert len(main.repairs)==len(review.wire)==1
    assert 'unbound_text_quantity' in json.dumps(main.repairs,ensure_ascii=False)
    assert all('host_issues' not in p for p in review.wire[0]['parts'].values())
    assert '9999' not in review.wire[0]['rendered_candidate']
    requests=[r for r in raw.payloads if r.get('response_format')=={'type':'json_object'}]
    assert len(requests)==1 and requests[0]['max_tokens']==16384 and requests[0]['timeout']<=600
    assert requests[0]['extra_body']=={'thinking':{'type':'enabled'},'reasoning_effort':'low'}
    metrics=loop._publication_review_metrics
    assert metrics['fix_scope']['fix_parts']==0 and metrics['reasoning_tokens'] is None
    assert metrics['independent_quality']=='unassessed' and metrics['false_rejections'] is None
    (tmp_path/'narrow-audit.json').write_text(json.dumps(dict(requests=raw.payloads,metrics=metrics,
        feedback=main.repairs,answer=answer,layer='local dispatch and B/host separation; natural quality unassessed'),ensure_ascii=False),'utf-8')
