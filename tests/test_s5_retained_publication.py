"""Retained-body coverage through the real publication and typed SDK boundary.

Saved natural text is immutable. Fixed decisions prove host orchestration only,
never that a new natural reviewer will make these semantic judgements.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS
import zipfile

import pytest

from data_agent.agent.publication.contracts import HostSnapshot, encode
from data_agent.agent.publication.service import PublicationService
from tests.support.audit_return import bind
from tests.test_trusted_publication_pipeline import claim, requirement, snapshot, draft, text_part, outcomes
from tests.test_trusted_publication_semantics import engine


def fixed_review(seen, dispositions=(), *, coverage='accept', fault=None):
    def review(request):
        seen.append(deepcopy(request))
        content = [p for p in request['parts'] if p['kind'] == 'text']
        verdicts = {p['part_id']: dispositions[i] if i < len(dispositions) else 'accept'
                    for i, p in enumerate(content)}
        rows = []
        for p in request['parts']:
            aggregate = p['kind'] in {'request', 'style', 'constraint'}
            disposition = coverage if aggregate else verdicts[p['part_id']]
            refs = p['requirement_ids'] + p['claim_refs']
            if aggregate:
                assert 'support_refs' in p, 'coverage must describe retained public support'
                refs = [ref for ref in p['support_refs'] if verdicts.get(ref, 'accept') == 'accept']
                if fault == 'rejected': refs = [next(pid for pid, v in verdicts.items() if v == 'reject')]
                if fault == 'self': refs = [p['part_id']]
                if fault == 'foreign': refs = ['other_session_part']
                if fault == 'background': refs = ['context_only']
                if fault == 'requirement_only': refs = p['requirement_ids']
                if not refs and disposition != 'accept': refs = p['requirement_ids']
            rows.append(dict(part_id=p['part_id'], disposition=disposition,
                reason='固定裁决验证保留依赖；不签自然语义质量。', evidence_refs=refs))
            if p.get('request_root'):
                rows[-1]['obligation_checks'] = [{'source': {'start': 0, 'end': len(p['text'])},
                    'kind': 'result', 'outcome': 'satisfied' if disposition == 'accept' else 'missing',
                    'support_refs': [ref for ref in refs if ref in p['support_refs']], 'reason': 'Explicit retained-body wiring.'}]
        return bind(request, document(request,rows))
    return review


def original15():
    directory = Path('artifacts/s5-native-diagnostic15-r3')
    manifest = json.loads((directory/'closed-run-manifest.json').read_text('utf-8'))
    with zipfile.ZipFile(directory/'closed-run-originals.zip') as z:
        name = 'sessions/172d7c600859/analyses/answer_08cb4f744579a1115777d0dc.json'
        raw = z.read(name)
        assert 'sha256:'+hashlib.sha256(raw).hexdigest() == manifest['files'][name]['sha256']
        answer = json.loads(raw)
        arguments = json.loads(answer['submission_trace']['raw_arguments'])
        chunks = json.loads(z.read('provider-requests/0004-response.json'))
    # Confirm the test consumes the exact SDK tool arguments, not a rewritten
    # phrase selected to make a new policy pass.
    wire = ''.join(c['choices'][0]['delta'].get('tool_calls', [{}])[0].get('function', {}).get('arguments', '')
                   for c in chunks if c.get('choices') and c['choices'][0]['delta'].get('tool_calls'))
    assert json.loads(wire) == arguments
    root = next(r for r in answer['source_snapshot']['requirements'] if r.get('request_root'))
    value = {'schema':'answer_bindings.v3', 'sections':[{'requirement_ids':[root['id']],
        'parts':[{'kind':'text', **p} for p in arguments['content']]}]}
    return answer, HostSnapshot(encode(answer['source_snapshot'])), value


def test_diag15_complete_original_optional_rejection_does_not_fail_retained_rewrite():
    old, host, value = original15()
    seen = []
    answer = PublicationService(host, auditor=fixed_review(seen, ['accept']*4+['reject'])).publish(encode(value)).as_dict()
    assert len(seen) == 1
    assert [p['text'] for p in seen[0]['parts'] if p['kind']=='text'] == [p['text'] for p in value['sections'][0]['parts']]
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert value['sections'][0]['parts'][4]['text'] not in answer['body']
    assert all(p['text'] in answer['body'] for p in value['sections'][0]['parts'][:4])
    assert seen[0]['answer_context']['answer_baselines'][0]['body'] == old['source_snapshot']['requirements'][-1]['answer_baseline']['body']
    assert any(t['disposition']=='reject' for t in answer['render_trace'])
    assert '下一步建议未核' not in answer['body']


@pytest.mark.parametrize('fault', ['rejected','self','foreign','background','requirement_only'])
def test_coverage_cannot_depend_on_rejected_missing_background_or_cyclic_support(fault):
    req = dict(requirement(claims=['total'], purposes=['interpretation']), source_request='解释当前总额')
    host = snapshot(requirements=[req], claims=[claim(),claim('context_only',999)])
    seen = []
    answer = PublicationService(host, auditor=fixed_review(seen, ['accept','reject'], fault=fault)).publish(
        draft(host,[text_part('已核解释。', refs=['total']), text_part('拒绝的可选内容。',refs=['total'])])).as_dict()
    assert outcomes(answer)['r1']['status'] == 'partial'
    assert 'context_only' not in seen[0]['parts'][-1]['support_refs']
    assert any(i['code'] in {'audit_evidence','audit_support'} for i in answer['issues'])
    assert '已核解释。' in answer['body'] and '拒绝的可选内容。' not in answer['body']


def test_only_required_action_removed_still_fails_without_clearing_correct_facts():
    req = dict(requirement(claims=['total'], purposes=['conditional_action']), source_request='交付总额及条件行动')
    host = snapshot(requirements=[req], claims=[claim()])
    answer = PublicationService(host, auditor=fixed_review([], ['reject'], coverage='reject')).publish(
        draft(host,[text_part('这段是唯一必要行动。','conditional_action',['total'])])).as_dict()
    assert outcomes(answer)['r1']['status']=='partial'
    assert '120' in answer['body'] and '这段是唯一必要行动。' not in answer['body']


def test_optional_bad_reference_does_not_poison_independent_completed_coverage():
    req = dict(requirement(claims=['total'], purposes=['interpretation']), source_request='解释总额')
    host = snapshot(requirements=[req], claims=[claim()])
    answer = PublicationService(host, auditor=fixed_review([])).publish(draft(host,[
        text_part('正确完整解释。',refs=['total']), {'kind':'claim','ref':'foreign'}])).as_dict()
    assert outcomes(answer)['r1']['status']=='answered'
    assert any(i['code']=='unknown_claim_ref' for i in answer['issues'])


def test_actual_audit_sdk_limits_support_to_this_body_and_retains_quality_reason():
    from data_agent.agent.publication.audit import admit_review, audit_tool_definition, review_parts
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from jsonschema import Draft7Validator
    req = dict(requirement(claims=['total'], purposes=['interpretation']), source_request='解释总额')
    host = snapshot(requirements=[req], claims=[claim()])
    captured=[]
    def reviewer(request):
        captured.append(request)
        content, coverage = request['parts']
        from tests.support.audit_return import document
        wire=document(request,[
            dict(part_id=content['part_id'],disposition='accept',reason='措辞可改进，重要边界保持。',evidence_refs=['total']),
            dict(part_id=coverage['part_id'],disposition='accept',reason='保留正文覆盖原需求。',evidence_refs=[content['part_id']])])
        def transport(**kw):
            schema=kw['tools'][0]['function']['parameters'];Draft7Validator.check_schema(schema)
            Draft7Validator(schema).validate(wire)
            wrong=deepcopy(wire);wrong['coverage']['request']['evidence_refs']={'other_session_part':True}
            assert list(Draft7Validator(schema).iter_errors(wrong))
            return NS(choices=[NS(message=NS(content='审核伴随说明不替代typed裁决。',tool_calls=[NS(id='review',function=NS(name='submit_review',arguments=encode(wire)))]),finish_reason='tool_calls')])
        client=LLMClient(model_id='private/retained-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
        response=client.chat([{'role':'user','content':encode(request)}],system='审核数据相关开放片段',tools=[audit_tool_definition(request)])
        bound=admit_review(request,response)
        decisions,status=review_parts(request,lambda _:bound)
        assert status=='reviewed'
        assert decisions[coverage['part_id']]['evidence_refs']==[content['part_id']]
        return bound
    answer=PublicationService(host,auditor=reviewer).publish(draft(host,[text_part('当前总额的解释。',refs=['total'])])).as_dict()
    assert len(captured)==1 and outcomes(answer)['r1']['status']=='answered'
    assert next(t for t in answer['render_trace'] if t['kind']=='request')['evidence_refs']==['s0p0']
    assert next(t for t in answer['render_trace'] if t['kind']=='text')['reason']=='措辞可改进，重要边界保持。'


@pytest.mark.parametrize('required_missing', [False, True])
def test_normal_loop_retained_optional_and_required_missing_have_distinct_outcomes(engine, required_missing):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.m05_transport import M05Transport, OPTIONAL_REJECTED_TEXT
    loop, _ = engine
    loop.context.workspace.add('orders',pd.DataFrame({'amount':[10]*12}))
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    replay=M05Transport(fault='unsupported_open' if required_missing else 'retained_optional')
    loop.client=LLMClient(model_id='private/retained-loop',max_tokens=65536,transport=replay,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    loop.run_turn_structured('请计算记录数与amount总额并解释证据限制。')
    first=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    if required_missing:
        assert any(o['status']!='answered' for o in first['requirement_outcomes'])
        assert '1200' not in first['body'] and '120' in first['body']
    else:
        loop.run_turn_structured('请改成业务负责人表达，强调可行动含义，保持数字、范围和证据等级。')
        second=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert all(o['status']=='answered' for a in (first,second) for o in a['requirement_outcomes'])
        assert OPTIONAL_REJECTED_TEXT not in second['body']
        assert any(t.get('disposition')=='reject' for t in second['render_trace'])
        assert len(replay.audit_requests)==2
        assert replay.audit_requests[-1]['answer_context']['answer_baselines'][0]['body']==first['body']
    assert sum(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)==1

from tests.support.audit_return import document
