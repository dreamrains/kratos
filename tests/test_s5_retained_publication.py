from tests.support.rendered_text import span_text
from tests.support.publication_inputs import persist_original_data, read_original_frame
import json as _component_json
from tests.support.component_drafts import compose_component
"""Retained-body coverage through the real publication and typed SDK boundary.

Saved natural text is immutable. Fixed decisions prove host orchestration only,
never that a new natural reviewer will make these semantic judgements.
"""
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest

from data_agent.agent.publication.contracts import digest, encode
from data_agent.agent.publication.service import PublicationService
from tests.support.audit_return import bind
from tests.test_trusted_publication_pipeline import claim, requirement, snapshot, draft, text_part, outcomes
from tests.test_trusted_publication_semantics import engine
from tests.test_publication_audit_view import host_reviews


def fixed_review(seen, dispositions=(), *, coverage='accept', fault=None):
    def review(request):
        seen.append(deepcopy(request))
        content = [p for p in request['parts'] if p['kind'] == 'text']
        verdicts = {p['part_id']: dispositions[i] if i < len(dispositions) else 'accept'
                    for i, p in enumerate(content)}
        from tests.support.review_contract_author import live_verdict
        if live_verdict(request):
            from data_agent.agent.publication.review_contract import decision_slots
            if fault is not None:
                raise ValueError('Retired support-selection faults need an explicit current-protocol witness.')
            decisions={}
            for slot, part in decision_slots(request).items():
                disposition = verdicts[part['part_id']] if part['kind'] == 'text' else coverage
                row={'disposition':'gap' if disposition in {'reject','unassessed'} else disposition,
                     'reason':'固定原判据：局部文字可保留，不代表未决原义务已经交付。'}
                if part['kind'] == 'text' and disposition == 'accept' and coverage != 'accept':
                    # Current gap-with-text preserves valid adjacent prose
                    # without silently turning the old missing-duty verdict
                    # into an accept for every assigned original duty.
                    row.update(disposition='gap', fixed_text=part['text'])
                decisions[slot]=row
            return bind(request, {'command':'submit_review','decisions':decisions})
        raise ValueError('Historical review requests are read-only.')
    return review


@pytest.mark.parametrize('fault', ['rejected','self','foreign','background','requirement_only'])
def test_coverage_cannot_depend_on_rejected_missing_background_or_cyclic_support(fault):
    req = dict(requirement(claims=['total'], purposes=['interpretation']), source_request='解释当前总额')
    host = snapshot(requirements=[req], claims=[claim(),claim('context_only',999)])
    seen = []
    answer = compose_component(PublicationService(host, auditor=fixed_review(seen, ['accept','reject'], coverage='reject')), sections=_component_json.loads(draft(host,[text_part('已核解释。', refs=['total']), text_part('拒绝的可选内容。',refs=['total'])])).get('sections', [])).as_dict()
    assert outcomes(answer)['r1']['status'] == 'partial'
    assert 'context_only' not in seen[0]['parts'][-1]['support_refs']
    # Source selection is now host-owned. Challenge that owner's unchanged
    # result-support guard directly; no fixture may silently drop an obsolete
    # model field and call the original source fault exercised.
    from data_agent.agent.publication.live_review import require_obligation_checks
    from data_agent.agent.publication.contracts import ContractError
    q = seen[0]; root = deepcopy(next(p for p in q['parts'] if p['kind']=='request'))
    root.pop('unsettled_ranges', None)
    parts = {p['part_id']:p for p in q['parts']}
    good, bad = [p for p in q['parts'] if p['kind']=='text']
    decisions = {good['part_id']:{'disposition':'accept'}, bad['part_id']:{'disposition':'reject'}}
    chosen = {'rejected':bad['part_id'], 'self':root['part_id'], 'foreign':'other_session_part',
              'background':'context_only', 'requirement_only':'r1'}[fault]
    check = {'source':{'start':0,'end':len(root['text'])}, 'kind':'result',
             'outcome':'satisfied', 'support_refs':['total']}
    require_obligation_checks(q, root, {'disposition':'accept','obligation_checks':[check]}, parts, decisions)
    with pytest.raises(ContractError):
        require_obligation_checks(q, root, {'disposition':'accept',
            'obligation_checks':[{**check,'support_refs':[chosen]}]}, parts, decisions)
    assert '已核解释。' in answer['body'] and '拒绝的可选内容。' not in answer['body']


def test_only_required_action_removed_still_fails_without_clearing_correct_facts():
    req = dict(requirement(claims=['total'], purposes=['conditional_action']), source_request='交付总额及条件行动')
    host = snapshot(requirements=[req], claims=[claim()])
    answer = compose_component(PublicationService(host, auditor=fixed_review([], ['reject'], coverage='reject')), sections=_component_json.loads(draft(host,[text_part('这段是唯一必要行动。','conditional_action',['total'])])).get('sections', [])).as_dict()
    assert outcomes(answer)['r1']['status']=='partial'
    assert '120' in answer['body'] and '这段是唯一必要行动。' not in answer['body']


def test_optional_bad_reference_does_not_poison_independent_completed_coverage():
    req = dict(requirement(claims=['total'], purposes=['interpretation']), source_request='解释总额')
    host = snapshot(requirements=[req], claims=[claim()])
    answer = compose_component(PublicationService(host, auditor=fixed_review([])), sections=_component_json.loads(draft(host,[
        text_part('正确完整解释。',refs=['total']), {'kind':'claim','ref':'foreign'}])).get('sections', [])).as_dict()
    assert outcomes(answer)['r1']['status']=='answered'
    assert any(i['code']=='unknown_claim_ref' for i in answer['issues'])


def test_actual_audit_sdk_limits_support_to_this_body_and_retains_quality_reason():
    from tests.support.audit_return import admit_review, review_parts
    from data_agent.agent.publication.audit import review_frame
    from data_agent.agent.publication.live_review import review_view, INSTRUCTIONS
    from data_agent.llm.client import LLMClient, bind_request_frame, bind_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    req = dict(requirement(claims=['total'], purposes=['interpretation']), source_request='解释总额')
    host = snapshot(requirements=[req], claims=[claim()])
    captured=[]
    accepted_units=[]
    def reviewer(request):
        captured.append(request)
        content, coverage = request['parts']
        from tests.support.audit_return import document
        wire=document(request,[
            dict(part_id=content['part_id'],disposition='accept',reason='措辞可改进，重要边界保持。',evidence_refs=['total']),
            dict(part_id=coverage['part_id'],disposition='accept',reason='保留正文覆盖原需求。',evidence_refs=[content['part_id']])])
        def transport(**kw):
            assert kw['response_format']=={'type':'json_object'} and 'tools' not in kw
            view=json.loads(kw['messages'][-1]['content'])
            assert view['response_contract']['decision_slots'] == ['part_0', 'part_1']
            assert view['parts']['part_0']['text']==content['text']
            wrong=deepcopy(wire);wrong['decisions']['part_0']['evidence_refs']={'other_session_part':True}
            refused,status=review_parts(request,lambda actual:bind(actual,wrong))
            assert status!='reviewed' and refused[content['part_id']]['issue']['code']=='invalid_fields'
            return NS(choices=[NS(message=NS(content=encode(wire),tool_calls=[]),finish_reason='stop')])
        client=LLMClient(model_id='private/retained-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
        frame=review_frame(request)
        with bind_request_purpose('publication_review'),bind_request_frame(frame):
            response=client.chat_once([{'role':'user','content':encode(review_view(request))}],system=INSTRUCTIONS,response_format={'type':'json_object'})
        bound=admit_review(request,response,expected_frame=frame)
        decisions,status=review_parts(request,lambda _:bound)
        assert status=='reviewed'
        assert decisions[content['part_id']]['disposition']=='accept'
        accepted_units.append(content['part_id'])
        assert set(decisions[coverage['part_id']]['evidence_refs']) == {'r1', 'total', *accepted_units}
        return bound
    answer=compose_component(PublicationService(host,auditor=reviewer), sections=_component_json.loads(draft(host,[text_part('当前总额的解释。',refs=['total'])])).get('sections', [])).as_dict()
    assert len(captured)==1 and outcomes(answer)['r1']['status']=='answered'
    assert accepted_units and set(next(t for t in answer['render_trace'] if t['kind']=='request')['evidence_refs']) == {
        'r1', 'total', *accepted_units}
    assert [t['part_id'] for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted'] == accepted_units
    assert next(t for t in answer['render_trace'] if t['kind']=='text')['reason']=='措辞可改进，重要边界保持。'


@pytest.mark.parametrize('required_missing', [False, True])
def test_normal_loop_retained_optional_and_required_missing_have_distinct_outcomes(engine, required_missing, host_reviews):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.m05_transport import BUSINESS_CONTENT, M05Transport, OPTIONAL_REJECTED_TEXT
    loop, _ = engine
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_inputs import load_original_input
    source=engine[1].workspace_resolved/'inbox'/'m05-original.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(b'amount\n'+b'10\n'*12)
    loaded,input_result=load_original_input(loop,source,'orders',action='reload_data')
    assert loaded and input_result['status']=='loaded',input_result
    replay=M05Transport(fault='unsupported_open' if required_missing else 'retained_optional', original_calculation='请计算记录数与amount总额并解释证据限制。')
    loop.client=LLMClient(model_id='private/retained-loop',max_tokens=65536,transport=replay,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    loop.run_turn_structured('请计算记录数与amount总额并解释证据限制。')
    assert loop.context.analysis_state.accepted_answers, loop.messages[-1]
    first_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    first = read_answer(loop.session_id, first_ref)
    if required_missing:
        assert any(o['status']!='answered' for o in first['requirement_outcomes'])
        assert '1200' not in first['body'] and '120' in first['body']
    else:
        first_path = engine[1].sessions_resolved / loop.session_id / first_ref['path']
        first_bytes = first_path.read_bytes()
        loop.run_turn_structured('请改成业务负责人表达，强调可行动含义，保持数字、范围和证据等级。')
        second=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert len(loop.context.analysis_state.accepted_answers)==2, loop.messages[-1].get('content')
        assert len(replay.authorization_requests)==len(replay.audit_requests)==len(host_reviews)==2
        proposal, = replay.rewrite_arguments
        assert set(json.loads(proposal))=={'source_answer','audience','scope','content'}
        raw_rewrite=second['submission_trace']['initial_raw_arguments']
        assert raw_rewrite==replay.terminal_arguments[-2]
        rewritten = json.loads(raw_rewrite)
        assert rewritten['content'] == [*BUSINESS_CONTENT, {'purpose':'conditional_action', 'text':OPTIONAL_REJECTED_TEXT}]
        assert replay.rewrite_repairs==1
        assert second['submission_trace']['raw_arguments']==replay.terminal_arguments[-1]
        repaired=json.loads(replay.terminal_arguments[-1])['replacements']
        assert len(repaired)==1 and repaired[0]['part_id']=='content:3'
        assert repaired[0]['content']['text']==OPTIONAL_REJECTED_TEXT
        assert all(o['status']=='answered' for a in (first,second) for o in a['requirement_outcomes'])
        assert all(a['audit_status'] == 'reviewed' for a in (first, second))
        assert OPTIONAL_REJECTED_TEXT not in second['body']
        assert all(part['text'] in second['body'] for part in BUSINESS_CONTENT)
        assert '下一步建议未核' not in second['body']
        assert len(replay.audit_requests)==2
        audit = replay.audit_requests[-1]
        assert [p['text'] for p in audit['parts'].values() if p['kind']=='text'] == [p['text'] for p in rewritten['content']]
        optional, = [p for p in host_reviews[-1]['parts'] if p['kind'] == 'text' and p['text'] == OPTIONAL_REJECTED_TEXT]
        rejected, = [t for t in second['render_trace'] if t['kind'] == 'text' and t['disposition'] == 'reject'
                     and t['part_id'] == optional['part_id']]
        assert digest(optional['text']) == digest(rewritten['content'][-1]['text']) == digest(OPTIONAL_REJECTED_TEXT)
        assert rejected['start'] is rejected['end'] is span_text(second, rejected) is None
        style, = [t for t in second['render_trace'] if t['kind'] == 'style']
        assert style['disposition'] == 'accepted' and optional['part_id'] not in style['evidence_refs']
        baseline, = {r['answer_baseline']['answer_id']:r['answer_baseline']
                      for r in host_reviews[-1]['requirements'] if r.get('answer_baseline')}.values()
        assert baseline['answer_ref'] == first_ref and baseline['answer_id'] == first['answer_id']
        assert first_path.read_bytes() == first_bytes and read_answer(loop.session_id, first_ref) == first
    assert sum(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)==1

from tests.support.audit_return import document
