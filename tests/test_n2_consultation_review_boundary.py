"""Ordinary model proposals cannot grant review exemption or completion."""

from data_agent.session.history import committed_answer_refs
from tests.support.publication_runtime import declare_review_original
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot
from copy import deepcopy
import json
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import is_publication_review
from data_agent.llm.client import Response

class FixedAuthor:
    def __init__(self,answer,*,verdict='accept',review_mode='normal',fixed=None):
        self.answer,self.verdict,self.review_mode,self.fixed=answer,verdict,review_mode,fixed
        self.generations=[];self.reviews=[]
    def chat(self, messages, system='', tools=None, **kw):
        from tests.support.markdown_emitter import markdown_from_typed
        assert '</accepted_answer_contract>' in system
        self.generations.append(deepcopy(messages))
        return Response(text=markdown_from_typed({'content': [{'purpose': 'knowledge', 'text': self.answer}]}))

    def stream_chat_structured(self, messages, system='', tools=None, **kw):
        from data_agent.llm.client import StreamComplete
        yield StreamComplete(response=self.chat(messages, system=system, tools=tools, **kw))

    def chat_once(self,messages,system='',response_format=None,**kw):
        assert response_format=={'type':'json_object'}
        if is_publication_review(system):
            view=json.loads(messages[-1]['content']);self.reviews.append(deepcopy(view))
            if self.review_mode=='unavailable':raise RuntimeError('Frozen local unavailable review')
            if self.review_mode=='generation_echo':return Response(text=json.dumps({'answer':self.answer,'needs_analysis':False}))
            decisions={slot:{'disposition':self.verdict,'reason':'Independent original question and supplied knowledge/data obligations oracle.'} for slot in view['parts']}
            if self.review_mode=='gap_keep':
                for slot,part in view['parts'].items():
                    if part['kind']=='text':decisions[slot]={'disposition':'gap','fixed_text':part['text'],'reason':'Unverified unchanged candidate cannot become a source.'}
            if self.fixed is not None:
                for slot,part in view['parts'].items():
                    if part['kind']=='text':decisions[slot]={'disposition':'fix','fixed_text':self.fixed,'reason':'Delete unsupported data assertion, retain independent general knowledge.'}
            response=Response(text=json.dumps({'command':'submit_review','decisions':decisions},ensure_ascii=False))
            if self.review_mode=='foreign_response':return self.foreign_response
            self.review_response=response
            return response
        raise AssertionError("Unexpected auxiliary request")

def turn(loop,question,author,streaming):
    loop.client=loop.auxiliary_llm_client=author
    if streaming:
        declare_review_original(loop,original=question)
        events=list(loop.stream_turn(question));return ''.join(e['text'] for e in events if e['type']=='text_delta'),events
    declare_review_original(loop,original=question)
    return loop.run_turn_structured(question).content,[]

@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('question,fake',[
    ('orders共有多少条记录？','orders共有999条记录。'),
    ('orders的记录数是多少？','orders的记录数为999。'),
    ('How many records are in orders?','orders contains 999 records.'),
    ('共有多少条记录？','共有999条记录。'),
    ('orders的数据是否完整？','orders数据完整，没有任何缺失。'),
])
def test_knowledge_proposal_never_exempts_uncomputed_data(engine,streaming,question,fake,tmp_path):
    loop,_=engine;author=FixedAuthor(fake,verdict='gap')
    from tests.support.publication_inputs import read_original_frame
    assert len(read_original_frame(loop,'orders'))==12
    body,events=turn(loop,question,author,streaming)
    assert not loop.context.analysis_state.tool_receipts
    answer=loop._accepted_answer
    assert answer and answer['audit_status']!='not_applicable'
    assert all(r['status']!='answered' for r in answer['requirement_outcomes'])
    assert not answer['source_snapshot']['claims'] and not answer['source_snapshot']['data_identities']
    review=author.reviews[0]
    assert any(p['kind']=='request' and p['text']==question for p in review['parts'].values())
    (tmp_path/'original-and-terminal.json').write_text(json.dumps({'question':question,'false_generation':fake,'review':review,'answer':answer,'events':events},ensure_ascii=False,indent=2),encoding='utf-8')

@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('review_mode',['unavailable','generation_echo'])
def test_numeric_consultation_requires_actual_current_review(engine,streaming,review_mode):
    loop,_=engine;author=FixedAuthor('p值的范围是0到1。',review_mode=review_mode)
    body,_=turn(loop,'p值的取值范围是什么？',author,streaming)
    assert loop._accepted_answer and all(r['status']!='answered' for r in loop._accepted_answer['requirement_outcomes'])

@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('question,knowledge',[
    ('p值的取值范围是什么？','p值取值范围为0到1；它不能直接解释为假设为真的概率。'),
    ('什么是置信区间？','常见的95%置信水平描述长期重复抽样过程的覆盖率，不是这个具体区间包含固定参数的后验概率。'),
])
def test_general_numeric_knowledge_survives_same_once_review_and_cold_export(engine,streaming,question,knowledge):
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;author=FixedAuthor(knowledge)
    body,_=turn(loop,question,author,streaming)
    saved=load_session(loop.session_id);message=saved['messages'][-1];answer=read_answer(loop.session_id,message['answer_ref'])
    assert answer['body']==body and answer['audit_status']=='reviewed'
    assert answer['requirement_outcomes'][0]['status']=='answered'
    assert not answer['source_snapshot']['claims'] and not answer['source_snapshot']['data_identities']
    from contextvars import Context
    cold=Context().run(read_answer,loop.session_id,message['answer_ref'])
    assert cold==answer and cold['body']==knowledge


@pytest.mark.parametrize('streaming', [False, True])
def test_exact_selected_long_answer_reaches_main_and_same_single_review(engine, streaming):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import digest
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.support.rewrite_author import supplied_material
    from tests.test_n2_multiturn_context import fixed_client

    loop, cfg = engine
    original = '详细说明观察、推断与因果的区别，完整保留方法限制。'
    body = ('描述当前观测范围，区分统计推断和业务因果；方法前提须结合采样设计核对。\n' * 150
            + '末段限制：未执行随机或可信识别设计时，不能保证行动收益。')
    assert len(body.encode('utf-8')) > 12_000 and len(body) < 12_000
    first = FixedAuthor(body)
    assert turn(loop, original, first, streaming)[0] == body
    reference, = deepcopy(committed_answer_refs(loop.session_id))
    old = read_answer(loop.session_id, reference)
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    prompt = '将刚才的完整答复改为通俗表达；保留末段限制，不重新分析。'
    plain = '这份材料能说明观察到了什么。要推断更大范围，还要看抽样方法。' + body.splitlines()[-1]

    class Rewrite(NativeRewriteModel):
        def __init__(self):
            super().__init__()
            self.terminal_content = [{'purpose':'knowledge', 'text':plain}]
            self.materials = []
        def chat(self, messages, system='', tools=None, **kwargs):
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            if '</accepted_answer_contract>\n' in system and response.text and not response.tool_calls:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                slot, = view['answer_slots']
                material = supplied_material(view, messages, slot)
                self.materials.append(material)
            return response

    rewrite, sdk = Rewrite(), []
    rewrite.review_originals.update([original, prompt])
    rewrite.review_texts.add(plain)
    client = fixed_client(rewrite, sdk)
    reply, _ = turn(loop, prompt, client, streaming)
    assert reply == plain
    main, = rewrite.materials
    assert main['answer_id'] == old['answer_id'] and main['body'] == body
    review, = [row for row in sdk if row['purpose']=='publication_review']
    wire = json.loads(review['messages'][-1]['content'])
    prior, = [row for row in wire['prior_context']['accepted_answers'] if row['answer_id']==old['answer_id']]
    assert prior['answer_ref'] == reference and prior['accepted_body'] == body
    assert 'body_omitted' not in prior and digest(prior['accepted_body']) == old['content_sha256']
    receipts = loop.context.analysis_state.tool_receipts
    assert receipts and all(row['tool_name'] == 'read_file' for row in receipts)
    assert [row['arguments']['offset'] for row in receipts] == list(range(0, len(body), 2000))
    assert all('sha256:' + row['arguments']['expected_sha256'] == reference['sha256']
               and row['arguments']['path'] == reference['path'] for row in receipts)
    assert read_answer(loop.session_id, reference)==old and path.read_bytes()==raw


def test_prior_knowledge_review_never_authorizes_a_new_data_question(engine):
    loop,_=engine
    first=FixedAuthor('p值范围为0到1。')
    body,_=turn(loop,'p值的范围是什么？',first,False)
    old=deepcopy(loop._accepted_answer)
    second=FixedAuthor('orders共有999条记录。',review_mode='foreign_response')
    second.foreign_response=first.review_response
    body,_=turn(loop,'orders共有多少条记录？',second,False)
    assert second.answer not in body and len(second.reviews)==1
    assert all(r['status']!='answered' for r in loop._accepted_answer['requirement_outcomes'])
    from data_agent.agent.publication.accepted_answers import read_answer
    reference=committed_answer_refs(loop.session_id)[0]
    assert read_answer(loop.session_id,reference)==old


def test_relative_consultation_review_receives_exact_accepted_context(engine):
    loop,_=engine
    first=FixedAuthor('p值范围为0到1。')
    turn(loop,'p值的范围是什么？',first,False)
    old=deepcopy(loop._accepted_answer)
    second=FixedAuthor('这个范围不表示原假设为真的概率。')
    body,_=turn(loop,'你说的p值，应该怎样理解这个范围？',second,False)
    assert body==second.answer and len(second.generations[0])==3
    prior=second.reviews[0]['prior_context']['accepted_answers'][0]
    assert prior['accepted_body']==first.answer
    assert second.reviews[0]['prior_context']['prior_requests'][0]['text']=='p值的范围是什么？'
    assert prior['answer_ref']['answer_id']==old['answer_id']
    assert not second.reviews[0]['claims'] and not second.reviews[0]['products']
    assert loop._accepted_answer['audit_status']=='reviewed'


def test_general_knowledge_label_does_not_change_how_a_wrong_number_is_handled(engine):
    from tests.support.publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    loop,_=engine
    request(loop,'计算orders实际记录数，并解释相关概念。',{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},purposes=['knowledge'])
    execute(loop,'describe_dataset',{'name':'orders','record_count':True})
    snapshot=component_snapshot(loop);candidate=json.loads(draft(snapshot))
    candidate['sections'][0]['parts'].append({'kind':'text','purpose':'knowledge','text':'orders共有999条记录。'})
    # The label neither exempts nor condemns the number: the host names 999 for
    # the review, and that review's refusal keeps it out of the published body.
    reviewer=FixedAuthor('orders共有999条记录。',verdict='gap');loop.auxiliary_llm_client=reviewer
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(json.dumps(candidate,ensure_ascii=False)).get('sections', []))
    assert error is None and '999' not in body and '12' in body
    named,=[part['unbound_quantities'] for part in reviewer.reviews[0]['parts'].values()
            if part.get('text')=='orders共有999条记录。']
    assert named==['999']
    assert not any(i['code']=='unbound_text_quantity' for i in loop._accepted_answer['issues'])


@pytest.mark.parametrize('expired',[False,True])
def test_actual_sdk_consultation_and_review_share_original_budget_and_deadline(engine,tmp_path,expired):
    from types import SimpleNamespace as NS
    from data_agent.llm.client import LLMClient,_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    loop,_=engine;calls=[];states=[]
    def transport(**kw):
        purpose=_request_purpose.get();calls.append({'purpose':purpose,**{k:v for k,v in kw.items() if k not in {'api_key','api_base'}}})
        state=loop.context.turn_state;states.append(state)
        if purpose == 'main':
            state.budget.max_elapsed_seconds=123
            if expired:state.started_at-=124
            from tests.support.markdown_emitter import markdown_from_typed
            args = {'content': [{'purpose':'knowledge','text':'p值范围是0到1。'}]}
            return NS(choices=[NS(message=NS(content=markdown_from_typed(args),tool_calls=[]),
                finish_reason='stop')],usage={})
        assert purpose=='publication_review'
        view=json.loads(kw['messages'][-1]['content'])
        text=json.dumps({'command':'submit_review','decisions':{slot:{'disposition':'accept','reason':'Independent numeric knowledge oracle; no dataset fact.'} for slot in view['parts']}},ensure_ascii=False)
        return NS(choices=[NS(message=NS(content=text,tool_calls=[]),finish_reason='stop')],usage={})
    client=LLMClient(model_id='openai/glm-5.3',max_tokens=65536,timeout=900,transport=transport,request_policy=ONE_SHOT)
    body,_=turn(loop,'p值的范围是什么？',client,False)
    assert [call['purpose'] for call in calls] == (['main'] if expired else ['main', 'publication_review'])
    assert all(s is states[0] for s in states)
    assert client.max_tokens==65536 and all(c['num_retries']==0 for c in calls)
    if expired:
        assert '0到1' not in body and all(r['status']!='answered' for r in loop._accepted_answer['requirement_outcomes'])
    else:
        audit=calls[1]
        assert '0到1' in body and audit['timeout']<=123
        assert audit['extra_body']=={'thinking':{'type':'enabled'},'reasoning_effort':'low'}
        assert audit['max_tokens']==16384
    (tmp_path/'actual-purpose-requests.json').write_text(json.dumps(calls,ensure_ascii=False,indent=2),encoding='utf-8')


def test_mixed_false_proposal_keeps_independent_numeric_knowledge_but_not_data_completion(engine):
    loop,_=engine
    good='p值范围为0到1，不能解释为假设为真的概率。'
    author=FixedAuthor(good+' orders共有999条记录。',verdict='gap',fixed=good)
    body,_=turn(loop,'p值的范围是什么，并告诉我orders共有多少条记录？',author,False)
    assert good in body and '999' not in body
    assert not loop._accepted_answer['source_snapshot']['claims']
    assert all(r['status']!='answered' for r in loop._accepted_answer['requirement_outcomes'])


@pytest.mark.parametrize('root_verdict',['accept','gap'])
def test_a_kept_gap_note_never_completes_the_request(engine,root_verdict):
    # The review may keep an unverified sentence as a gap note: the host names
    # its number, no longer refuses it, and the note never completes the request.
    loop,_=engine;author=FixedAuthor('orders共有999条记录。',verdict=root_verdict,review_mode='gap_keep')
    body,_=turn(loop,'orders共有多少条记录？',author,False)
    assert '999' in body and len(author.reviews)==1
    named,=[part['unbound_quantities'] for part in author.reviews[0]['parts'].values()
            if part.get('text')=='orders共有999条记录。']
    assert named==['999']
    assert all(r['status']!='answered' for r in loop._accepted_answer['requirement_outcomes'])


def test_normal_typed_generation_preserves_numeric_knowledge_admission(engine):
    from tests.support.publication_runtime import AppClient
    loop, _ = engine
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop)
    author.native.content = 'p值的取值范围为0到1。'
    body, _ = turn(loop, 'p值的取值范围是什么？', author, False)
    assert body == author.native.content and len(author.native.audit_requests) == 1
    assert loop._accepted_answer['audit_status'] == 'reviewed'
    assert loop._accepted_answer['requirement_outcomes'][0]['status'] == 'answered'
    assert not loop._accepted_answer['source_snapshot']['claims']


@pytest.mark.parametrize('review_mode',['generation_echo','unavailable'])
def test_original_orders999_response_alone_never_authorizes_publication(engine,review_mode):
    loop,_=engine;author=FixedAuthor('orders共有999条记录。',review_mode=review_mode)
    body,_=turn(loop,'orders共有多少条记录？',author,False)
    from tests.support.publication_inputs import read_original_frame
    assert len(read_original_frame(loop,'orders'))==12
    assert all(r['status']!='answered' for r in loop._accepted_answer['requirement_outcomes'])
    assert not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize("route", ["direct", "sdk"])
@pytest.mark.parametrize("streaming", [False, True])
def test_original_count_uses_host_grant_exact_source_and_one_review(engine, route, streaming):
    from tests.support.publication_runtime import AppClient, published_refs
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_native_business_contracts import seed

    prompt = "请计算 orders 的实际记录数。"
    loop, _ = engine
    seed(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    args = {"name": "orders", "record_count": True, "sum_columns": []}
    author = AppClient(loop, "describe_dataset", args)
    declare_review_original(author, original=prompt)
    requests = []
    client = fixed_client(author, requests) if route == "sdk" else author
    body, events = turn(loop, prompt, client, streaming)
    answer = loop._accepted_answer
    assert body == answer["body"] and "12" in body
    assert answer["audit_status"] == "reviewed" and len(author.native.audit_requests) == 1
    assert [row["status"] for row in answer["requirement_outcomes"]] == ["answered"]
    receipt, = [r for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == "describe_dataset"]
    assert receipt["arguments"] == args
    shown, = [c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer, "claim")]
    assert shown["value"] == 12 and shown["label"] == "记录数"
    assert [r["receipt_id"] for r in shown["basis_refs"]] == [receipt["id"]]
    owner, = [r for r in loop.context.analysis_state.answer_requirements if r.get("request_root")]
    assert owner["original_text"] == prompt
    assert owner["source_data_identities"]["orders"] == loop.context.workspace._publication_data_identity("orders")
    if route == "sdk":
        assert requests[-1]["purpose"] == "publication_review"
        assert {row["purpose"] for row in requests} == {"main", "publication_review"}
    assert not [e for e in events if e["type"] in {"error", "suspended"}]
