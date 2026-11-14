"""diag06 unchanged typed proposals against original owned results, no Provider."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS
import zipfile

import pytest
from tests.test_trusted_publication_semantics import engine

ORIGINAL = Path('tests/fixtures/s5-refactor-diag06')


def _original_loop(cfg):
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.intent import TurnIntent
    manifest = json.loads((ORIGINAL/'manifest.json').read_text('utf-8'))
    for n, sha in manifest['files'].items():
        assert 'sha256:'+hashlib.sha256((ORIGINAL/n).read_bytes()).hexdigest() == sha
    sid = manifest['original_session_id']
    dest = cfg.sessions_resolved/sid
    dest.mkdir()
    with zipfile.ZipFile(ORIGINAL/'original-session.zip') as archive:
        assert all((dest/n).resolve().is_relative_to(dest.resolve()) for n in archive.namelist())
        archive.extractall(dest)
    loop = AgentLoop(client=object(), session_id=sid)
    loop._reset_turn_tracking()
    loop._publication_turn_id=json.loads((dest/'run_state.json').read_text('utf-8'))['turn_id']
    loop.messages = deepcopy(load_canonical_history(sid).messages)
    loop._last_jsonl_idx = len(loop.messages)
    loop.context.turn_requirement_ids = [r['id'] for r in loop.context.analysis_state.answer_requirements]
    loop.context.turn_receipt_ids = [r['id'] for r in loop.context.analysis_state.tool_receipts]
    loop.context.turn_intent = TurnIntent('directed_analysis', 'clear', 'unknown', 'scope', 'guide_analysis')
    loop._restore_workspace()
    return loop


@pytest.mark.parametrize('streaming', [False, True])
@pytest.mark.parametrize('number', [8, 10])
def test_diag06_raw_typed_submission_through_actual_client_and_owned_receipts(engine, monkeypatch, streaming, number):
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    _, cfg = engine
    loop = _original_loop(cfg)
    import data_agent.agent.publication.runtime as runtime
    original_view=json.loads((ORIGINAL/f'original-request-view-{number:02}.json').read_text('utf-8'))
    # Replay the original provided fact/scope view as well as the unchanged
    # response. Full original proofs and currentness are still checked by host.
    monkeypatch.setattr(runtime,'model_publication_context',lambda *a,**k:deepcopy(original_view))
    raw = (ORIGINAL/f'original-terminal-{number:02}.json').read_text('utf-8')
    captured = []
    def transport(**request):
        captured.append(request)
        assert any(t['function']['name']=='submit_answer' for t in request['tools'])
        if not request.get('stream'):
            return NS(choices=[NS(message=NS(content='',tool_calls=[NS(id='original',function=NS(name='submit_answer',arguments=raw))]),finish_reason='tool_calls')])
        def parts():
            for offset in range(0,len(raw),17):
                yield NS(choices=[NS(delta=NS(content=None,tool_calls=[NS(index=0,id='original' if offset==0 else None,
                    function=NS(name='submit_answer' if offset==0 else None,arguments=raw[offset:offset+17]))]),finish_reason=None)])
            yield NS(choices=[NS(delta=NS(content=None,tool_calls=None),finish_reason='tool_calls')])
        return parts()
    loop.client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    with use_agent_context(loop.context):
        # This archive has no canonical request_root. Preserve that historical
        # host-ownership negative instead of inventing a current permission.
        # Parse its unchanged original bytes via the real sync/stream SDK seam;
        # it is not a normal AgentLoop turn or semantic authorization test.
        from data_agent.agent.publication.turns import RequestFrame,terminal_tool_definitions,request_source_view
        from data_agent.llm.client import bind_request_frame,StreamComplete
        # The explicit offered archive view was already supplied above. Bind
        # actual canonical offsets and current read-only snapshot correlation;
        # no request root, permission, receipt or successful product is added.
        actual_snapshot=runtime.snapshot_for_turn(loop, require_root=False).as_dict()
        loop._publication_terminal_requirements=deepcopy(actual_snapshot['requirements'])
        loop._publication_terminal_products={kind:{item['id']:deepcopy(item) for item in actual_snapshot[key]}
            for kind,key in (('claim','claims'),('artifact','artifacts'),('effect','effects'))}
        loop._publication_request_source=request_source_view(loop)
        loop._publication_request_view=deepcopy(original_view)
        tools=terminal_tool_definitions(loop)
        frame=RequestFrame.capture(loop,tools=tools)
        loop._active_request_frame=frame
        with bind_request_frame(frame):
            system='<accepted_answer_contract>Archived original SDK parser/host-owner negative.</accepted_answer_contract>\n'+json.dumps(original_view,ensure_ascii=False)
            if streaming:
                decoded=list(loop.client.stream_chat_structured(messages=loop._provider_messages(),system=system,tools=tools))
                response=next(event.response for event in decoded if isinstance(event,StreamComplete))
            else:
                response=loop.client.chat(messages=loop._provider_messages(),system=system,tools=tools)
        assert response.tool_calls[0].raw_arguments==raw
        assert len(captured)==1
        # The typed-to-local-publisher contract now also checks offered context
        # proofs. These copied absolute roots were never fresh permission grants.
        # Do not resign them. The offered-subset invariant is checked below with
        # independently produced current proofs and the same actual SDK path.
        with pytest.raises(ContractError) as error:prepare_terminal_draft(loop,response)
        assert error.value.code=='answer_owner'
        view=json.loads(captured[0]['messages'][0]['content'].split('</accepted_answer_contract>\n',1)[1])
        visible={c[0] for c in view['claims']}
        assert len(visible)==2
        actual={c[0]:c[2] for c in view['claims']}
        assert 12 in actual.values() and 120 in actual.values()
        # The immutable archive keeps its original absolute permission roots.
        # Moving it cannot regrant those roots or sign a completed old task.
        # Fresh normal-App tests separately require both mandatory deliveries.
        assert loop._publication_runtime[1].as_dict()['requirements'][0]['gap']['status']=='evidence_insufficient'
        assert not loop.context.analysis_state.accepted_answers


def test_current_proofs_cannot_authorize_products_omitted_from_actual_offered_context(engine,monkeypatch):
    from tests.test_s5_typed_terminal import _computed,_submission
    from tests.test_s5_method_parameters import _actual_frame
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    import data_agent.agent.publication.runtime as runtime
    loop,_=engine
    _computed(loop)
    host=runtime.snapshot_for_turn(loop, require_root=False).as_dict()
    required={c['id'] for c in host['claims'] if c.get('target',{}).get('statistic') in {'rows','sum'}}
    assert len(required)==2
    actual=runtime.model_publication_context
    def subset(*args,**kwargs):
        view=actual(*args,**kwargs)
        assert len(view['claims'])>len(required)
        view['claims']=[c for c in view['claims'] if (c['id'] if isinstance(c,dict) else c[0]) in required]
        return view
    monkeypatch.setattr(runtime,'model_publication_context',subset)
    frame=_actual_frame(loop)
    response=_submission(frame,{'content':[{'purpose':p,'text':'当前快照限制内的解释与条件建议。'}
        for p in ('interpretation','limitation','conditional_action')]})
    with pytest.raises(ContractError) as error:prepare_terminal_draft(loop,response)
    assert error.value.code=='request_context_view'
    assert runtime.snapshot_for_turn(loop, require_root=False).as_dict()==host
    assert not loop.context.analysis_state.accepted_answers


def test_original_message_refs_survive_tool_rounds_but_old_frames_do_not(engine):
    from tests.test_s5_method_parameters import _prepare, _actual_frame
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    _prepare(loop)
    first=_actual_frame(loop)
    original=json.loads(first.request_source_json)
    loop.messages.append({'role':'system','content':'A local argument rejection; same original user request.'})
    loop._auto_save()
    second=_actual_frame(loop)
    current=json.loads(second.request_source_json)
    assert original['message_ref']==current['message_ref']
    assert original['spans']==current['spans']
    with pytest.raises(ContractError):first.validate(loop)
    second.validate(loop)


def test_nonempty_main_content_cannot_bypass_original_once_audit(engine):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.m05_transport import M05Transport
    from data_agent.agent.publication.runtime import read_answer
    loop,_=engine
    loop.context.workspace.add('orders',pd.DataFrame({'amount':[10]*12}))
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    replay=M05Transport(fault='unsupported_open')
    loop.client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=replay,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    loop.run_turn_structured('计算记录数与amount总额，解释限制并给建议。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert '1200' not in answer['body']
    assert any(t.get('kind')=='text' and t.get('disposition')=='reject' for t in answer['render_trace'])
    assert len(replay.audit_requests)==1
    assert any(c['value']==12 for c in answer['source_snapshot']['claims'])
    assert any(c['value']==120 for c in answer['source_snapshot']['claims'])


def test_internal_typed_draft_fault_does_not_request_model_json_repair(engine):
    from tests.test_s5_typed_terminal import _computed
    from tests.support.publication_runtime import publish
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    _computed(loop)
    before=deepcopy(loop.messages)
    with pytest.raises(ContractError) as error:publish(loop,'not JSON')
    assert error.value.code=='request_terminal_draft'
    assert loop.messages==before
    assert not loop._turn_finalization_recovery_used
