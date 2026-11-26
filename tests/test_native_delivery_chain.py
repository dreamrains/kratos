from tests.support.rendered_text import span_text
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.publication.snapshots import freeze_host_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""diag19 originals across discovery, publication and canonical request ownership."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import zipfile

import pytest
from jsonschema import Draft7Validator
from tests.test_trusted_publication_semantics import engine

ART = Path('artifacts/s5-native-diagnostic19-r1')

def original(name):
    manifest_path = ART/'closed-run-manifest.json'
    archive_path = ART/'closed-run-originals.zip'
    missing = [str(path) for path in (manifest_path, archive_path) if not path.is_file()]
    if missing:
        pytest.skip('Original diag19 unavailable: ' + ', '.join(missing))
    manifest=json.loads(manifest_path.read_text('utf-8'))
    with zipfile.ZipFile(archive_path) as archive:
        raw=archive.read(name)
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==manifest['files'][name]['sha256']
    return json.loads(raw)

def review19():
    request=original('provider-requests/0008-request.json')
    response=original('provider-requests/0008-response.json')
    return json.loads(request['messages'][-1]['content']),json.loads(response['choices'][0]['message']['tool_calls'][0]['function']['arguments'])

def original_main_response(number):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace
    q=original(f'provider-requests/{number:04}-request.json')
    chunks=original(f'provider-requests/{number:04}-response.json')
    def obj(v):
        if isinstance(v,dict):return SimpleNamespace(**{k:obj(x) for k,x in v.items()})
        return [obj(x) for x in v] if isinstance(v,list) else v
    client=LLMClient(model_id='private/diag19-original',max_tokens=65536,
        transport=lambda **_:iter(obj(chunks)),request_policy=ONE_SHOT)
    return list(client.stream_chat_structured(messages=q['messages'][1:],system=q['messages'][0]['content'],
        tools=[t['function'] for t in q['tools']]))[-1].response

@pytest.mark.parametrize('number,expected',[(1,['describe_dataset','describe_dataset','tool_search']),
    (2,['tool_search','tool_search']),(3,['submit_answer']),(5,['describe_dataset','describe_dataset']),
    (6,[]),(7,['submit_answer'])])
def test_diag19_complete_original_main_responses_replay_through_sdk(number,expected):
    response=original_main_response(number)
    assert [c.name for c in response.tool_calls]==expected
    q=original(f'provider-requests/{number:04}-request.json')
    schemas={t['function']['name']:t['function']['parameters'] for t in q['tools']}
    for call in response.tool_calls:Draft7Validator(schemas[call.name]).validate(call.arguments)


@pytest.mark.parametrize('group', [
    ('describe_dataset', 'describe_dataset', 'tool_search'),
    ('tool_search', 'tool_search'),
    ('submit_answer',),
    ('describe_dataset', 'describe_dataset'),
    (),
    ('submit_answer',),
])
def test_diag19_documented_main_call_shapes_through_current_sdk(engine, group):
    """Exercise the documented call groups with fixed chunks and today's schemas."""
    from data_agent.agent.publication.turns import terminal_tool_definition
    from data_agent.llm.client import LLMClient, StreamComplete
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.tools.registry import registry
    from tests.test_s5_whole_answer_contract import sdk

    contract = [terminal_tool_definition(), registry.get('tool_search').to_llm_schema(),
                registry.get('describe_dataset').to_llm_schema()]
    payloads = {
        'describe_dataset': ({'name': 'M04-hyp-v1', 'record_count': True, 'sum_columns': ['amount']},
                             {'name': 'M04-hyp-v1_raw', 'record_count': True, 'sum_columns': ['amount']}),
        'tool_search': ({'keyword': '读取数据行明细 preview rows read_file'},
                        {'keyword': 'run_python python 执行计算'}),
        'submit_answer': ({'content': [], 'products': []},),
    }
    offsets = dict.fromkeys(payloads, 0)
    chunks = []
    for index, name in enumerate(group):
        raw = json.dumps(payloads[name][offsets[name]], ensure_ascii=False)
        offsets[name] += 1
        first, remaining = raw[:len(raw)//2], raw[len(raw)//2:]
        chunks.extend((
            {'choices': [{'finish_reason': None, 'delta': {'content': None, 'tool_calls': [
                {'index': index, 'id': f'documented_call_{index}', 'type': 'function',
                 'function': {'name': name, 'arguments': first}}]}}]},
            {'choices': [{'finish_reason': None, 'delta': {'content': None, 'tool_calls': [
                {'index': index, 'id': None, 'function': {'name': None, 'arguments': remaining}}]}}]},
        ))
    if not group:
        chunks.append({'choices': [{'finish_reason': None,
                                    'delta': {'content': '先保留基于回执的事实。', 'tool_calls': None}}]})
    chunks.append({'choices': [{'delta': {'content': None, 'tool_calls': None},
                                'finish_reason': 'tool_calls' if group else 'stop'}]})
    sent = []
    def transport(**kwargs):
        sent.append(kwargs)
        return iter(sdk(chunks))

    client = LLMClient(model_id='private/diag19-documented-offline', transport=transport, request_policy=ONE_SHOT)
    result, = [e.response for e in client.stream_chat_structured(
        [{'role': 'user', 'content': '核对原来源及其证据边界。'}], tools=contract)
        if isinstance(e, StreamComplete)]
    assert tuple(call.name for call in result.tool_calls) == group
    schemas = {t['function']['name']: t['function']['parameters'] for t in sent[0]['tools']}
    for call in result.tool_calls:
        Draft7Validator(schemas[call.name]).validate(call.arguments)
    if not group:
        assert result.text == '先保留基于回执的事实。'
    assert len(sent) == 1


def test_sealed_diag11_review_neighbor_is_readable_without_any_live_decision():
    from data_agent.agent.publication.audit import review_parts
    from data_agent.agent.publication.contracts import encode
    from tests.support.sdk_roundtrip import read_review_document
    from tests.test_s5_whole_answer_contract import original as diag11

    wire, response = (diag11('0007-' + kind + '.json') for kind in ('request', 'response'))
    request = json.loads(wire['messages'][-1]['content'])
    raw = response['choices'][0]['message']['tool_calls'][0]['function']['arguments']
    saved = read_review_document(raw)
    before = encode([request, saved])
    parts = {part['part_id']: part for part in request['parts'] if part['kind'] == 'text'}
    reference_claims = {c['id'] for c in request['claims']}
    assert len(parts) >= 2 and reference_claims
    assert any(d['disposition'] == 'accept' and
               reference_claims.intersection(parts[d['part_id']]['claim_refs'], d['evidence_refs'])
               for d in saved['decisions'] if d['part_id'] in parts)
    assert all(fault not in reference_claims for fault in ('foreign-session-fact', 'other-business-fact'))
    decisions, status = review_parts(request, lambda _: pytest.fail('Sealed audit request reached live dispatch'))
    assert status == 'unavailable' and decisions
    assert all(d['disposition'] == 'unassessed' and d['issue']['code'] == 'audit_request_version'
               for d in decisions.values())
    assert encode([request, read_review_document(raw)]) == before


@pytest.mark.parametrize('query,expected',[
    ('读取数据行明细 preview rows read_file','preview_data'),
    ('run_python python 执行计算','run_python'),
    ('preview head 查看前几行 数据预览','preview_data'),
    ('compare periods difference 比较','compare_periods'),
])
def test_original_and_cross_interface_search_queries_find_actual_capability(engine,query,expected):
    from data_agent.tools.registry import tool_search
    result=json.loads(tool_search(query))
    assert expected in [t['name'] for t in result['tools']]
    assert result['matches']==result['returned']==len(result['tools'])
    found=next(t for t in result['tools'] if t['name']==expected)
    assert set(found)=={'name','description','description_truncated','relevance'} and len(found['description'])<=200

@pytest.mark.parametrize('research',[False,True,'quoted','negated'])
def test_core_domain_operations_are_in_actual_first_sdk_view(engine,research):
    loop,_=engine
    loop._reset_turn_tracking()
    content = '检验当前orders数据。' + {
        False: '', True: '提出竞争假设并记录证据。',
        'quoted': '请检验“两个报告记录的是同一件事”。',
        'negated': '不要检验“两个报告记录的是同一件事”。',
    }[research]
    loop.messages.append(dict(role='user',content=content,request_id='native-first-view'))
    loop._prepare_analysis_turn(content)
    required = {'preview_data', 'propose_hypotheses', 'record_evidence_record',
                'replace_current_analysis_source', 'tool_search'}
    prepared = loop._prepare_provider_request()
    assert any(m['role'] == 'user' and m['content'] == content for m in loop.messages)
    definitions={t['name']:t for t in prepared['tools']}
    assert required<=definitions.keys()
    assert not {'continue_analysis', 'withdraw_current_analysis'} & definitions.keys()
    from data_agent.tools.registry import registry
    assert all(definitions[n]['parameters']==registry.get(n).argument_schema() for n in required)
    assert not loop.context.analysis_state.tool_receipts
    assert not loop.context.analysis_state.hypothesis_sets


@pytest.mark.parametrize('ref',['foreign-session-fact','other-business-fact'])
def test_current_scoped_return_keeps_independent_neighbor(ref):
    from tests.test_review_source_ownership import request,compiled
    from data_agent.agent.publication.live_review import scoped_request,review_view
    from data_agent.agent.publication.audit import review_parts
    from tests.support.audit_return import bind
    q=request()
    q['parts'][0]['host_bindings']=compiled(q)
    neighbor=deepcopy(q['parts'][0]);neighbor['part_id']='independent'
    q['parts'].append(neighbor)
    q=scoped_request(q)
    before=deepcopy(q)
    view=review_view(q)
    assert len(view['claims'])==1 and view['claims'][0]['dataset']=='current.csv'
    assert view['parts']['part_0']['sources']==view['parts']['part_1']['sources']==['c0']
    decisions,status=review_parts(q,lambda actual:bind(actual,{'command':'submit_review','decisions':{
        'part_0':{'disposition':'accept','evidence_refs':[ref]},
        'part_1':{'disposition':'accept','reason':'保留独立同源原值。'}}}))
    assert status!='reviewed' and decisions['p']['disposition']=='unassessed'
    assert decisions['p']['issue']['code']=='invalid_fields'
    assert decisions['independent']['disposition']=='accept'
    assert decisions['independent']['mechanical_sources']['claims']==['owned']
    assert q==before

def test_diag19_original_review_is_readonly_and_current_return_preserves_same_owner_fact():
    from tests.support.sdk_roundtrip import read_review_document
    from data_agent.agent.publication.audit import review_parts
    from data_agent.agent.publication.contracts import digest,encode
    request,response=review19()
    before=encode([request,response])
    assert read_review_document(encode(response))==response
    # Captured source selection is historical data, never a fresh verdict.
    fact='c_8db5346c814d57a099d1dae0'
    row=next(r for r in response['decisions'] if r['part_id']=='s4p0')
    part=next(p for p in request['parts'] if p['part_id']=='s4p0')
    assert fact in row['evidence_refs'] and fact in part['claim_refs']
    assert any(c['id']==fact for c in request['claims'])
    calls=[]
    old,status=review_parts(request,lambda value:calls.append(value))
    assert not calls and status!='reviewed'
    assert old['s4p0']['disposition']=='unassessed' and old['s4p0']['issue']['code']=='audit_request_version'
    assert encode([request,response])==before
    assert digest(encode(read_review_document(encode(response))))==digest(encode(response))

@pytest.mark.parametrize('ref',['foreign-session-fact','other-business-fact'])
def test_review_scope_does_not_become_all_visible_or_cross_business_evidence(ref):
    from tests.support.sdk_roundtrip import read_review_document
    request,response=review19()
    assert read_review_document(response)==response
    # Original namespace and good-neighbor identity stay readable. Live source
    # selection refusal is tested below on the current independent wire.
    bad=next(p for p in request['parts'] if p['part_id']=='s4p0')
    good=next(p for p in request['parts'] if p['part_id']=='s5p0')
    assert bad['part_id']!=good['part_id']
    assert ref not in bad['claim_refs'] and ref not in good['claim_refs']
    assert ref not in {c['id'] for c in request['claims']}
    assert next(r for r in response['decisions'] if r['part_id']=='s5p0')['disposition']=='accept'

def test_original_repeated_gap_is_host_body_and_new_publish_has_one_original_request_block():
    state=original('sessions/c273ae2101fe/analysis_state.json')
    ref=state['accepted_answers'][-1]
    manifest=json.loads((ART/'closed-run-manifest.json').read_text('utf-8'))
    name=next(n for n in manifest['files'] if '/analyses/answer_' in n and original(n)['answer_id']==ref['answer_id'])
    old=original(name)
    root=next(r for r in old['source_snapshot']['requirements'] if r.get('request_root'))
    assert old['body'].count(root['source_request']+'：')==3
    _assert_three_requirements_share_one_gap(old['source_snapshot'])


def test_documented_diag19_three_unfinished_requirements_share_one_current_gap():
    from tests.test_trusted_publication_pipeline import claim, requirement, snapshot

    contract = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_bytes())
    text = contract['scenario_inputs']['M04']['prompts'][1]
    rows = claim('record-count', 3) | {'label': '记录数', 'unit': '条'}
    total = claim('amount-total', 30) | {'label': 'amount：sum'}
    requirements = [
        dict(requirement('root', claims=['record-count', 'amount-total']), source_request=text, request_root=True),
        dict(requirement('version', claims=['record-count']), source_request=text),
        dict(requirement('hypotheses', claims=['amount-total']), source_request=text),
    ]
    host = snapshot(requirements=requirements, claims=[rows, total])
    _assert_three_requirements_share_one_gap(host.as_dict(), historical_layout=False)


def _assert_three_requirements_share_one_gap(source_snapshot, *, historical_layout=True):
    from data_agent.agent.publication.contracts import HostSnapshot,encode
    from data_agent.agent.publication.service import PublicationService
    from tests.test_s5_retained_publication import fixed_review
    host=freeze_host_snapshot(**{key: value for key, value in source_snapshot.items() if key != 'schema'})
    root=next(r for r in source_snapshot['requirements'] if r.get('request_root'))
    sections=[dict(requirement_ids=[r['id']],parts=[dict(kind='claim',ref=c) for c in r['claim_ids']])
              for r in source_snapshot['requirements'] if not r['withdrawn']]
    answer=compose_component(PublicationService(host,auditor=fixed_review([],coverage='reject')), sections=_component_json.loads(encode(dict(schema=CURRENT_ANSWER_SCHEMA,sections=sections))).get('sections', [])).as_dict()
    assert answer['source_snapshot']==source_snapshot
    returned_requirements=answer['source_snapshot']['requirements']
    assert len(returned_requirements)==3 and {r['id'] for r in returned_requirements}=={r['id'] for r in source_snapshot['requirements']}
    assert all(r['source_turn']==root['source_turn'] and r['source_request']==root['source_request'] for r in returned_requirements)
    root_gaps=[t for t in answer['render_trace'] if t['kind']=='gap' and t['ref']==root['id']]
    assert len(root_gaps)==1 and root_gaps[0]['requirement_ids']==[root['id']]
    public_gap = span_text(answer, root_gaps[0])
    if historical_layout:
        assert public_gap=='原请求：部分完成；原请求仍有未完成或未核的交付。'
        assert '| 记录数 | 3 条 |' in answer['body'] and '| amount：sum | 30（单位未知） |' in answer['body']
    else:
        assert public_gap.startswith('原请求：部分完成；')
        assert public_gap.endswith('原请求仍有未完成或未核的交付。')
        assert '记录数：3 条' in answer['body'] and 'amount：sum：30（单位未知）' in answer['body']
    assert answer['body'].count(span_text(answer, root_gaps[0]))==1
    assert all(o['status']=='partial' for o in answer['requirement_outcomes'])
    gaps=[t for t in answer['render_trace'] if t['kind']=='gap']
    assert len(gaps)==3 and len({(t['start'],t['end']) for t in gaps})==1
    for t in gaps:assert answer['body'][t['start']:t['end']]==span_text(answer, t)
    assert {o['requirement_id'] for o in answer['requirement_outcomes']}=={r['id'] for r in source_snapshot['requirements']}

def test_original_domain_records_are_visible_to_main_and_original_once_review(engine, monkeypatch):
    from data_agent.agent.publication import runtime
    from tests.test_native_business_contracts import PublicModel, seed

    actual_review = runtime._review_once
    host_reviews = []

    def observe(loop, request):
        host_reviews.append(deepcopy(request))
        return actual_review(loop, request)

    monkeypatch.setattr(runtime, '_review_once', observe)
    loop,_=engine;seed(loop)
    candidates=[dict(statement='amount存在变化',claim_type='descriptive',target_metrics=['amount'],decision_rule={'predicate':'changed'}),
                dict(statement='渠道造成变化',claim_type='causal',target_metrics=['amount'])]
    actions = [('start_analysis', {'datasets': ['orders']}),
        ('propose_hypotheses',dict(data='orders',candidates=candidates)),
        ('compare_periods',dict(name='orders',date_col='day',period_a='2026-09-01~2026-09-06',period_b='2026-09-07~2026-09-12',metrics='amount'))]
    model = PublicModel(actions, batch_actions=True, authorization_permissions='all')
    model.coalesce_tools = {name for name, _ in actions}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='检验两种竞争假设，保留原版本关系。')
    loop.run_turn_structured('检验两种竞争假设，保留原版本关系。')
    proposal, = model.authorization_requests
    from collections import Counter
    assert Counter(row['name'] for row in proposal['proposed_actions'].values()) == Counter(name for name, _ in actions)
    assert model.calls.count('start_analysis') == 1
    host_review, = host_reviews
    req=next(r for r in host_review['requirements'] if r.get('request_root'))
    registered=loop.context.analysis_state.hypothesis_sets
    assert registered and req['business_context']['hypothesis_sets']==[
        {k:v[k] for k in ('id','dataset','sha256','source_data_identity')} for v in registered]
    assert req['business_context']['source_changes']==[]
