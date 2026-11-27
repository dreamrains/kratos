"""Closed R2 failures at their existing owners; these are not natural acceptance."""
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import declare_review_original
from tests.support.component_drafts import component_snapshot
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.test_trusted_publication_semantics import engine

FIXTURE = Path('tests/fixtures/s5rf02-m01')


def test_r2_q1_original_wrong_level_is_rejected_and_same_checks_at_owner_are_valid(tmp_path):
    import hashlib
    import re
    from decimal import Decimal
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.audit import review_frame
    from data_agent.agent.publication.live_review import scoped_request
    from data_agent.agent.publication.answer_references import build_reference_catalog, compile_runs
    from data_agent.agent.publication.numeric_literals import numeric_atoms
    from tests.support.audit_return import admit_review, review_parts, document, bind
    from data_agent.agent.publication.contracts import ContractError, encode, digest
    from data_agent.llm.client import Response, ToolCall, bind_request_purpose, bind_request_frame

    request_path, arguments_path = FIXTURE / 'q1-audit-request.json', FIXTURE / 'q1-audit-arguments.json'
    request_bytes, arguments_bytes = request_path.read_bytes(), arguments_path.read_bytes()
    assert hashlib.sha256(request_bytes).hexdigest() == 'd425acd428781c08936b07f7b6fafb1b1813056bae4657b6f8946699e846fdfa'
    assert hashlib.sha256(arguments_bytes).hexdigest() == '22febba92395c0f859327923c1cfcf9c68ca275216eff6f6ddb7aa4feaf225cc'
    frozen_request, original = json.loads(request_bytes), json.loads(arguments_bytes)
    frozen_original = deepcopy(original)
    assert frozen_request['schema'] == 'publication_audit_request.v5'
    historical = Response(tool_calls=[ToolCall('review', 'submit_review', deepcopy(original),
        raw_arguments=json.dumps(original, ensure_ascii=False))])
    with pytest.raises(ContractError) as old_request:
        admit_review(frozen_request, historical)
    assert old_request.value.code == 'audit_request_version'

    # The historical file-rule premise is retired. Keep all four original
    # paragraphs and protocol witnesses, but grant no project alpha origin.
    request=deepcopy(frozen_request);request['schema']=AUDIT_REQUEST_SCHEMA
    catalog=build_reference_catalog([],requirements=request['requirements'])
    assert not any(row.get('rule_id')=='project_alpha' for row in catalog.values())
    alpha='retired-project-alpha-reference'
    contents=[p for p in request['parts'] if p['kind']=='text']
    root=next(p for p in request['parts'] if p.get('request_root'))
    assert root['text']=='什么是 p 值，如何正确解释？' and len(contents)==4
    assert request['claims']==frozen_request['claims']==[]

    def example(text,label,constants,uses,expected):
        # Explicit positional declarations by this fixed main author. Never
        # choose a source by finding a matching value in a result or review.
        atoms=numeric_atoms(text)
        assert [a['literal'] for a in atoms]==expected
        assert len(atoms)==len(uses)
        runs=[];cursor=0
        for atom,use in zip(atoms,uses):
            start,end=atom['source']['start'],atom['source']['end']
            if start>cursor:runs.append({'text':text[cursor:start]})
            runs.append({'constant':use} if isinstance(use,str) else use)
            cursor=end
        if cursor<len(text):runs.append({'text':text[cursor:]})
        return {'example':{'label':label,'constants':constants,'runs':runs}}

    first=contents[0]['text']
    authored=[[example(first,'例如',{'null':0,'r':.3,'p':.02,'alpha':.05},
        ['null','r','p','null','r',{'constant':'p','display':{'style':'percent','decimals':0}},'alpha'],
        ['0','0.3','0.02','0','0.3','2%','0.05'])]]
    assert Decimal('.02')*100==2 and Decimal('.02')<Decimal('.05')

    second=contents[1]['text']
    start=second.index('正确写法示例：');opening=second.index('"',start);end=second.index('"',opening+1)+1
    local=second[start:end]
    replacements=[(m.start(),m.end(),{'ref':alpha}) for m in re.finditer(r'0\.05',second[:start])]
    assert len(replacements)==3
    replacements.append((start,end,example(local,'示例',{'r':.12,'p':.03,'null':0},
        ['r','p','null'],['0.12','0.03','0'])))
    def interleave(text,replacements):
        runs=[];cursor=0
        for start,end,run in sorted(replacements,key=lambda item:item[0]):
            assert cursor<=start<end<=len(text)
            if start>cursor:runs.append({'text':text[cursor:start]})
            runs.append(run);cursor=end
        if cursor<len(text):runs.append({'text':text[cursor:]})
        return runs
    authored.append(interleave(second,replacements))

    third=contents[2]['text']
    denied=[
        ('"p = 0.03 表示原假设有 3% 的概率为真"','——错。p 值以 H₀ 为真为**前提条件**'),
        ('"p = 0.03 表示结论有 97% 的概率正确"','——错。它不是结论正确率。'),
        ('"p ≥ 0.05 证明两组无差异/无关联"','——错。只能说明当前证据不足以拒绝 H₀')]
    pieces=[];cursor=0
    for quote,denial in denied:
        assert third.count(quote)==1 and third.count(denial)==1
        start=third.index(quote);end=start+len(quote)
        if start>cursor:pieces.append({'text':third[cursor:start]})
        pieces.append({'denied_quote':quote,'denial':denial});cursor=end
    if cursor<len(third):pieces.append({'text':third[cursor:]})
    authored.append([{'example':{'label':'常见误解','constants':{'p':.03,'alpha':.05},'runs':pieces}}])
    fourth=contents[3]['text']
    replacements=[(m.start(),m.end(),{'ref':alpha}) for m in re.finditer(r'0\.05',fourth)]
    assert len(replacements)==1
    authored.append(interleave(fourth,replacements))
    unavailable={contents[1]['part_id'],contents[3]['part_id']}
    local_compiled=compile_runs([example(local,'示例',{'r':.12,'p':.03,'null':0},['r','p','null'],['0.12','0.03','0'])],catalog)
    assert local_compiled['text']==local
    for part,runs in zip(contents,authored):
        if part['part_id'] in unavailable:
            with pytest.raises(ContractError) as absent:compile_runs(runs,catalog)
            assert absent.value.code=='answer_reference_foreign'
            part['host_bindings']=[]
        else:
            compiled=compile_runs(runs,catalog)
            assert compiled['text']==part['text']
            assert compiled['claim_refs']==compiled['selected_claim_refs']==[]
            part['host_bindings']=compiled['host_bindings']

    # Two original questions, bound by the host before dispatch. The model
    # cannot return their coordinates, count, types or support choices.
    split=root['text'].index('，')+1
    root['unsettled_ranges']=[
        {'source':{'start':0,'end':split},'kind':'explanation','purposes':['knowledge']},
        {'source':{'start':split,'end':len(root['text'])},'kind':'explanation','purposes':['interpretation']}]
    request['draft_digest']=digest(encode(authored))
    request=scoped_request(request);before_review=deepcopy(request)
    assert len(original['coverage']['obligation_checks'])==2
    assert all(c['kind']=='explanation' and c['outcome']=='satisfied' for c in original['coverage']['obligation_checks'])
    frame=review_frame(request)
    with bind_request_purpose('publication_review'),bind_request_frame(frame):
        historical_current=Response(tool_calls=[ToolCall('review','submit_review',deepcopy(original))])
    with pytest.raises(ContractError) as old_channel:
        admit_review(request,historical_current,expected_frame=frame)
    assert old_channel.value.code=='typed_audit_required'
    rows=[{'part_id':part['part_id'],'disposition':'gap' if part['part_id'] in unavailable else 'accept',
           'reason':'Current request/history supplies no agreed project significance threshold.' if part['part_id'] in unavailable else original['decisions'][part['decision_slot']]['reason']}
          for part in contents]
    corrected=document(request,rows)
    assert set(corrected)=={'command','decisions'} and set(corrected['decisions'])=={'part_0','part_1','part_2','part_3'}
    text_only=deepcopy(corrected)
    old_decisions,old_status=review_parts(request,lambda actual:bind(actual,text_only))
    assert old_status=='incomplete' and old_decisions[root['part_id']]['issue']['code']=='audit_missing_decision'
    # The four captured text reasons remain unchanged. A separately authored
    # current original vote supplies semantics, never an echoed coverage map.
    corrected=document(request,rows+[{'part_id':root['part_id'],'disposition':'accept',
        'reason':'Explicit original vote: examples labelled, incorrect quotes denied, rules and limits retained.'}])
    # The two retired rule-dependent paragraphs cannot be silently kept by
    # a vote over the former four-paragraph composition.
    rejected,status=review_parts(request,lambda actual:bind(actual,corrected))
    assert status=='incomplete' and rejected[root['part_id']]['issue']['code']=='audit_unit_composition'
    assert all(rejected[p['part_id']]['disposition']=='reject' for p in contents if p['part_id'] in unavailable)
    assert all(rejected[p['part_id']]['disposition']=='accept' for p in contents if p['part_id'] not in unavailable)
    # A fixed legal main composition retains the original definition/example
    # and denials unchanged. Both original questions and their source ranges
    # remain; the host, rather than an echoed coverage map, settles them.
    request=deepcopy(request)
    legal=[p for p in request['parts'] if p['kind']=='text' and p['part_id'] not in unavailable]
    current_root=next(p for p in request['parts'] if p.get('request_root'))
    current_root['support_refs']=[p['part_id'] for p in legal]
    request['parts']=[*legal,current_root]
    request.pop('_text_evidence',None)
    request['draft_digest']=digest(encode([authored[0],authored[2]]))
    request=scoped_request(request);before_review=deepcopy(request)
    corrected=document(request,[row for row in rows if row['part_id'] not in unavailable]+[
        {'part_id':root['part_id'],'disposition':'accept',
         'reason':'Original definition and interpretation are answered by the unchanged example and denials; no project threshold is asserted.'}])
    wrong_level=deepcopy(corrected)
    wrong_level['decisions']['obligation_checks']=deepcopy(original['coverage']['obligation_checks'])
    calls=[]
    def review(value):
        def once(actual):
            calls.append(deepcopy(actual));return bind(actual,value)
        return review_parts(request,once)
    decisions,status=review(wrong_level)
    (tmp_path/'q1-current-decisions.json').write_text(encode({'request':request,
        'decisions':decisions,'status':status,'raw':wrong_level}),encoding='utf-8')
    assert status=='incomplete'
    assert all(decisions[p['part_id']]['disposition']=='accept' for p in legal)
    assert any(issue['code']=='audit_part_ref' and issue['path']==['decisions','obligation_checks']
               for row in decisions.values() for issue in row.get('issues',[]))
    moved=deepcopy(wrong_level);moved['decisions'].pop('obligation_checks')
    assert moved==corrected
    decisions,status=review(moved)
    assert status=='reviewed'
    assert all(decisions[p['part_id']]['disposition']=='accept' for p in legal)
    checks=decisions[root['part_id']]['obligation_checks']
    assert [c['source'] for c in checks]==[r['source'] for r in root['unsettled_ranges']]
    assert len(checks)==2 and all(c['kind']=='explanation' and c['outcome']=='satisfied' for c in checks)
    assert len(calls)==2 and all(call==before_review for call in calls) and request==before_review
    assert [p['text'] for p in contents]==[p['text'] for p in frozen_request['parts'] if p['kind']=='text']
    for part in contents:
        if part['part_id'] not in unavailable:
            assert decisions[part['part_id']]['reason']==original['decisions'][part['decision_slot']]['reason']
        else:assert not part['host_bindings']
    assert original==frozen_original and request_path.read_bytes()==request_bytes and arguments_path.read_bytes()==arguments_bytes


def test_synthesis_hidden_raw_view_does_not_claim_sources_are_absent(engine):
    from tests.test_s5_typed_terminal import _computed
    loop, _ = engine
    frame = _computed(loop)
    # The retired synthesis phase grants no rights. Exercise the original
    # reader under a contraction of the current raw-data view instead.
    from dataclasses import replace
    prior=loop.context.workspace_scope
    loop._AgentLoop__context_operation('bind_dispatch',replace(prior,allowed_datasets=frozenset()))
    assert loop.context.workspace._publication_dataset_exists('M01-sales')
    assert loop.context.workspace.list_datasets() == {}
    receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    prompt = loop._get_system_prompt()
    assert '<no_data_recovery>' not in prompt
    actual=json.loads(prompt.split('</accepted_answer_contract>\n',1)[1])
    expected={row['ref'] for row in model_product_slots(json.loads(frame.view_json)).values()}
    assert expected and expected<={row['ref'] for row in model_product_slots(actual).values()}
    assert loop.context.workspace.list_datasets() == {}
    assert loop.context.workspace.get('M01-sales') is None
    assert loop.context.analysis_state.tool_receipts == receipts


def test_real_empty_workspace_keeps_missing_data_recovery(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    loop.context.workspace.remove('orders')
    original = '请分析上传数据，当前还没有上传。'
    # The retired intent flag/prompt marker is no longer a decision owner.
    # Exercise the unchanged question through the normal turn, with an explicit
    # independent missing-data author/reviewer; no tool or source is granted.
    model=_NativeProductModel('当前没有可分析的数据，请上传数据文件。',None,None,None,[],
        expected_result_available=False,authorization_permissions='none')
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original=original)
    response=loop.run_turn_structured(original)
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert not loop.context.workspace.list_datasets()
    assert '当前没有可分析的数据' in response.content and '上传数据文件' in response.content
    assert answer['body']==response.content
    assert not answer['source_snapshot']['claims'] and not loop.context.analysis_state.tool_receipts
    assert 'analysis_plan' not in loop.context.analysis_state.to_dict() and not model.authorization_requests
    assert len(model.audit_requests)==1
    assert [p['text'] for p in model.audit_requests[0]['parts'].values() if p['kind']=='request']==[original]
    assert all(o['status']!='answered' for o in answer['requirement_outcomes'])


def test_r2_q4_real_period_products_keep_same_receipt_counts_in_workbench_and_reject_tamper(engine, tmp_path):
    import pandas as pd
    from tests.support.plan_inputs import comparison_goal_deliveries
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.renderer import Renderer
    loop, cfg = engine
    data = pd.read_csv(FIXTURE / 'M01-action.csv', parse_dates=['date'])
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,'M01-action',data)
    metrics = ['amount', 'campaign_cost', 'net_contribution', 'orders']
    periods = ['2026-09-07~2026-09-13', '2026-09-14~2026-09-20']
    request(loop, '比较M01-action两个七日窗口的金额、活动成本、净贡献和订单数',
            comparison_goal_deliveries('M01-action', metrics, *periods))
    rid, result = execute(loop, 'compare_periods', {'name': 'M01-action', 'date_col': 'date',
        'metrics': ','.join(metrics), 'period_a': periods[0], 'period_b': periods[1]})
    assert result['period_a']['rows'] == result['period_b']['rows'] == 7
    assert result['period_a']['day_count'] == result['period_b']['day_count'] == 7
    assert {key: (value['period_a'], value['period_b']) for key, value in result['metrics'].items()} == {
        'amount': (700, 770), 'campaign_cost': (140, 175), 'net_contribution': (560, 595), 'orders': (70, 77)}
    component_snapshot(loop)  # Persist the same verified sources used by cold product readers.
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    claims,gaps,paths=read_products(loop.context.analysis_state,receipt,for_display=True)
    assert claims and not gaps
    renderer=Renderer(product_detail_paths=paths)
    renderer.bind_products(claims)
    for claim in claims:renderer.add_product('claim',claim,context=claims,part_id=claim['id'],requirement_ids=())
    rendered=renderer.body
    assert '前期：2026-09-07—2026-09-13（7天；7条）' in rendered
    assert '后期：2026-09-14—2026-09-20（7天；7条）' in rendered
    assert '未知天' not in rendered and '未知条' not in rendered
    assert not loop.context.analysis_state.accepted_answers  # A product view is not task completion.
    (tmp_path / 'q4-workbench-product.json').write_text(json.dumps({'receipt_id':rid,'body':rendered}, ensure_ascii=False), 'utf-8')
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == rid)
    path = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
    path.write_bytes(path.read_bytes() + b' ')
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as error:read_products(loop.context.analysis_state,receipt,for_display=True)
    assert error.value.code=='result_file_digest'


@pytest.mark.parametrize('streaming', [False, True])
def test_r2_q4_original_two_prose_responses_exhaust_existing_correction_without_publication(engine, streaming):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.execution_authorization import FixedAuthorizationClient
    loop, _ = engine
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    originals = [(FIXTURE / f'q4-call{n}-prose.txt').read_text('utf-8') for n in [18, 19]]
    seen = []

    def transport(**kwargs):
        assert len(seen) < 2, 'No third attempt or audit is allowed.'
        seen.append(kwargs)
        names = {t['function']['name'] for t in kwargs['tools']}
        assert 'submit_answer' in names and 'submit_review' not in names
        assert kwargs['num_retries'] == 0
        prose = originals[len(seen) - 1]
        if not kwargs.get('stream'):
            return NS(choices=[NS(message=NS(content=prose, tool_calls=[]), finish_reason='stop')])
        return iter([NS(choices=[NS(delta=NS(content=prose, tool_calls=None), finish_reason=None)]),
                     NS(choices=[NS(delta=NS(content=None, tool_calls=None), finish_reason='stop')])])

    loop.client = LLMClient(model_id='private/r2-terminal-replay', max_tokens=65536,
                            transport=transport, request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = FixedAuthorizationClient(permitted='none')
    # Only the terminal owner is exercised here; no q4 computation or permission
    # success is inferred from replaying prose in this isolated request.
    prompt = '解释这些已完成计算的限制，不执行新计算。'
    if streaming:
        declare_review_original(loop,original=prompt)
        events = list(loop.stream_turn(prompt))
        assert any(e['type'] == 'error' and e.get('code') == 'typed_terminal_required' for e in events)
        assert not any(e['type'] == 'text_delta' for e in events)
    else:
        declare_review_original(loop,original=prompt)
        result = loop.run_turn_structured(prompt)
        assert originals[-1] not in result.content
    assert len(seen) == 2 and loop._turn_finalization_recovery_used
    correction = [m for m in seen[1]['messages'] if m['role'] == 'system'
                  and 'typed_terminal_required' in (m.get('content') or '')]
    assert len(correction) == 1 and json.loads(correction[0]['content'])['recovery_remaining'] == 0
    assert not loop.context.analysis_state.accepted_answers
    assert loop.context.analysis_state.tool_receipts == before
