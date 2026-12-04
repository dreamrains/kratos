
from data_agent.session.history import committed_answer_refs
from tests.support.source_units import external_source_write
"""Original diag04 failures and the same host-owned proposal at both interfaces."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_s5_method_parameters import _prepare, _actual_frame
from tests.support.markdown_emitter import markdown_from_typed


def _admit(loop, frame, proposal, interface):
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.tool_execution import bind_turn_owner
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry
    if interface == 'tool':
        with bind_turn_owner(loop, frame):
            result = registry.execute('record_analysis_plan', {'plan_json': {'turn_proposal': proposal}})
        return result.data.get('code') if result.data.get('error') else None
    try:
        from data_agent.llm.client import Response, ToolCall
        response=Response(text=markdown_from_typed({'turn_proposal':proposal,'content':[]}))
        response.request_frame=frame
        prepare_terminal_draft(loop,response)
    except ContractError as exc:
        return exc.code


@pytest.mark.parametrize('index', range(7))
@pytest.mark.parametrize('interface', ['tool', 'terminal'])
def test_unedited_diag04_payload_is_not_silently_migrated(engine, index, interface):
    loop, _ = engine
    _prepare(loop)
    frame = _actual_frame(loop)
    original = json.loads(Path('tests/fixtures/s5-refactor-diag04/original-plan-proposals.json').read_text('utf-8'))[index]
    proposal = original['plan_json']['turn_proposal']
    before = deepcopy(loop.context.analysis_state.__dict__)
    assert _admit(loop, frame, proposal, interface)
    assert loop.context.analysis_state.__dict__ == before


def test_host_refs_preserve_repeated_original_spans_without_text_or_occurrence(engine):
    from tests.support.publication_runtime import kernel_request_frame
    loop, _ = engine
    loop._reset_turn_tracking()
    original = '  相同问题；\r\n相同问题；\n第三项💡  '
    loop.messages.append({'role': 'user', 'content': original, 'request_id': 'verbatim'})
    frame = kernel_request_frame(loop,[])
    refs = json.loads(frame.request_source_json)
    repeated = [s for s in refs['spans'] if s['text'] == '相同问题；']
    assert len(repeated) == 2 and repeated[0]['ref'] != repeated[1]['ref']
    assert refs['request_id']=='verbatim' and refs['text']==original
    for span in repeated:
        assert frame.source_span(span['ref'])==span
        assert original[span['start']:span['end']]=='相同问题；'
    assert [s['start'] for s in repeated]==[2,9]
    whole=frame.source_span()
    assert whole['start']==0 and whole['end']==len(original) and whole['text']==original
    owner=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert owner['source_message_ref']=='verbatim' and owner['original_text']==original
    assert len(loop.context.analysis_state.answer_requirements)==1


@pytest.mark.parametrize('streaming', [False, True])
def test_reuse_and_typed_presentation_share_current_request_owner(engine, streaming):
    from tests.test_native_business_contracts import run,seed
    from tests.support.publication_runtime import NativeRewriteModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    run(loop,'计算orders的记录数和amount原合计，解释当前范围。',[
        ('describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})])
    state=loop.context.analysis_state
    before=deepcopy(state.answer_requirements)
    original=read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])
    receipts=deepcopy(state.tool_receipts)
    command='请改成业务负责人表达，数字和范围保持。'
    model=NativeRewriteModel('business');loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original=command)
    result=list(loop.stream_turn(command)) if streaming else loop.run_turn_structured(command)
    assert len(committed_answer_refs(state.session_id))==2,result
    current=read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])
    assert original==read_answer(loop.session_id,committed_answer_refs(state.session_id)[0])
    assert receipts==state.tool_receipts
    assert all(next(r for r in state.answer_requirements if r['id']==r0['id'])==r0 for r0 in before)
    owner=next(r for r in state.answer_requirements if r.get('request_root') and r.get('source_answer_id')==original['answer_id'])
    assert owner['original_text']==command
    style=next(r for r in state.answer_requirements if r.get('presentation_role')=='style')
    assert style['original_text']==command and style['source_answer_id']==original['answer_id']
    assert style['presentation_style']=='business' and style['presentation_scope']=='turn'
    accepted=lambda answer:{t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert accepted(current)==accepted(original)
    assert all(o['status']=='answered' for o in current['requirement_outcomes'])
    assert {12,180}<={c['value'] for c in current['source_snapshot']['claims'] if isinstance(c['value'],(int,float))}


def test_previous_request_span_cannot_claim_current_request_ownership(engine):
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    previous=kernel_request_frame(loop,[])
    ref=json.loads(previous.request_source_json)['message_ref']
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','request_id':'fresh_owner','content':'新请求；保持独立归属。'})
    current=kernel_request_frame(loop,[])
    before=deepcopy(loop.context.analysis_state.__dict__)
    with pytest.raises(ContractError) as error:current.source_span(ref)
    assert error.value.code=='request_source_ref'
    assert loop.context.analysis_state.__dict__==before


@pytest.mark.parametrize('fault', ['old_ref', 'unknown_target', 'root_presentation', 'result_as_presentation', 'scope_on_reuse', 'stale_version'])
def test_bad_refs_and_typed_changes_fail_without_partial_state(engine, fault):
    from tests.test_s5_request_tool_contract import _original_business
    loop, _ = engine
    _original_business(loop)
    target = loop.context.analysis_state.answer_requirements[0]['id']
    previous = _actual_frame(loop)
    loop._reset_turn_tracking()
    loop.messages.append({'role': 'user', 'content': '只改变表达。', 'request_id': 'new_owner'})
    loop._prepare_analysis_turn('只改变表达。')
    if fault == 'stale_version':
        import pandas as pd
        external_source_write(loop,'M01-sales', pd.DataFrame({'amount': [999]}),restore=True)
    frame = _actual_frame(loop)
    proposal = {'intent_type': 'result_followup', 'changes': [{'local_ref': 'r', 'op': 'reuse', 'target_ref': target}]}
    if fault == 'old_ref':
        proposal['changes'] = [{'local_ref': 'k', 'op': 'add', 'kind': 'knowledge',
                                'source_ref': json.loads(previous.request_source_json)['message_ref']}]
    elif fault == 'unknown_target': proposal['changes'][0]['target_ref'] = 'foreign_goal'
    elif fault == 'root_presentation': proposal['presentation_style'] = 'business'
    elif fault == 'result_as_presentation':
        proposal['changes'] = [{'local_ref': 's', 'op': 'replace', 'kind': 'presentation',
            'source_ref': json.loads(frame.request_source_json)['message_ref'], 'target_ref': target,
            'change_axis': 'presentation', 'presentation': {'role': 'style', 'style': 'business', 'scope': 'turn'}}]
    elif fault == 'scope_on_reuse': proposal['changes'][0]['deliveries'] = [{'invented': 'scope'}]
    before = deepcopy(loop.context.analysis_state.__dict__)
    assert _admit(loop, frame, proposal, 'tool')
    assert loop.context.analysis_state.__dict__ == before
