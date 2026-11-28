from __future__ import annotations
from tests.support.publication_runtime import declare_review_original
from tests.support.publication_runtime import is_publication_review

from data_agent.agent.loop import AgentLoop
from tests.test_trusted_publication_semantics import engine


def test_current_hypothesis_view_excludes_prior_business_ids(engine):
    import pandas as pd
    from tests.support.hypothesis_cases import amount_candidates,publish_original_candidate
    loop,_=engine
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[100.,105.,110.]})
    previous=publish_original_candidate(loop,frame,original='旧业务：检验旧版本解释。',
        candidates=amount_candidates(statement='旧版本解释'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'})
    original_source=loop.context.workspace._publication_data_identity('sales')
    current=publish_original_candidate(loop,None,original='独立新业务：检验销售额发生变化，不承接旧版本解释。',
        candidates=amount_candidates(statement='销售额发生变化'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'})
    assert loop.context.workspace._publication_data_identity('sales')==original_source
    pd.testing.assert_frame_equal(loop.context.workspace.get('sales'),frame)
    old={h['id'] for h in previous['hypothesis_set']['hypotheses']}
    now={h['id'] for h in current['hypothesis_set']['hypotheses']}
    supplied={h['hypothesis_id'] for h in current['snapshot'].as_dict()['hypotheses']}
    assert now<=supplied and not old.intersection(supplied)
    assert '销售额发生变化' in current['answer']['body']
    assert previous['answer']['body']!=current['answer']['body']


def test_current_measurement_identity_and_proposed_mismatch_remain_separate(engine):
    import pandas as pd
    from tests.support.hypothesis_cases import amount_candidates,publish_original_candidate
    loop,_=engine
    note={'measurements':[{'metric':'trend_slope','delta':0}],
        'competing_hypotheses':[{'candidate_index':0,'metric':'amount','observed':'flat','relation':'refutes'}]}
    actual=publish_original_candidate(loop,pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[100.,105.,110.]}),
        original='核销售额发生变化；趋势斜率注解不能替代amount的实际测量身份。',
        candidates=amount_candidates(statement='销售额发生变化'),action='analyze_time_series',
        arguments={'name':'sales','date_col':'day','value_col':'amount'},note=note)
    assert actual['result']['trend']['slope']==5
    assert actual['annotation']['measurements']==[{'metric':'trend_slope','delta':0}]
    candidate=actual['snapshot'].as_dict()['hypotheses'][0]
    assert candidate['text']=='销售额发生变化' and candidate['decision_rule']['metrics']==['amount']
    assert any(r['measurements']==note['measurements'] for r in candidate['evidence_records'])
    assert candidate['claim_refs']
    trace=next(t for t in actual['answer']['render_trace'] if t['kind']=='hypothesis' and t['ref']==candidate['hypothesis_id'])
    assert trace['relation']=='unresolved' and trace['semantic_reviewed']


def _wrap_up_count(loop):
    return sum(
        1
        for message in loop.messages
        if message.get("role") == "system" and "<analysis_wrap_up_guard>" in str(message.get("content") or "")
    )


def _finalization_count(loop):
    return sum(
        1
        for message in loop.messages
        if message.get("role") == "system" and "<analysis_finalization_mode>" in str(message.get("content") or "")
    )


def test_wrap_up_nudge_injects_once_after_the_threshold_round(monkeypatch):
    from data_agent.config import get_config

    monkeypatch.setattr(get_config(), "wrap_up_round", 2)
    loop = AgentLoop(client=None, session_id="wrap_up_nudge_unit")
    loop._reset_turn_tracking()
    loop._maybe_inject_wrap_up(round_num=1)
    assert _wrap_up_count(loop) == 0
    loop._maybe_inject_wrap_up(round_num=2)
    assert _wrap_up_count(loop) == 1
    loop._maybe_inject_wrap_up(round_num=3)
    assert _wrap_up_count(loop) == 1  # once per turn
    assert loop._turn_finalization_mode is False


def test_round_count_keeps_tools_available_even_after_one_success(engine,monkeypatch):
    from data_agent.config import get_config
    from tests.test_s5_method_parameters import _prepare
    from data_agent.llm.client import Response, StreamComplete
    loop,_=engine;_prepare(loop)
    monkeypatch.setattr(get_config(),'wrap_up_round',2)
    loop._turn_successful_substantive_tools={'curve_fitting'}
    loop._maybe_inject_wrap_up(2)
    class Capture:
        seen=[]
        def stream_chat_structured(self,**kwargs):
            self.seen.append(kwargs['tools'])
            yield StreamComplete(Response(text='private draft'))
    client=Capture();loop.client=client
    list(loop._model_round(3,streaming=True))
    assert client.seen and 'describe_dataset' in {d['name'] for d in client.seen[0]}
    assert not loop._turn_finalization_mode and _finalization_count(loop)==0


def test_failed_substantive_tool_does_not_unlock_finalization(monkeypatch):
    from data_agent.config import get_config

    monkeypatch.setattr(get_config(), "wrap_up_round", 1)
    loop = AgentLoop(client=None, session_id="wrap_up_failed_analysis")
    loop._reset_turn_tracking()
    loop._record_turn_tool_result("curve_fitting", '{"error":"insufficient data"}')
    loop._maybe_inject_wrap_up(round_num=1)

    assert loop._turn_finalization_mode is False
    assert _wrap_up_count(loop) == 1


def test_finalization_discards_unexecuted_tool_markup_then_allows_one_direct_answer(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    loop,_=engine
    class Recovering(_NativeProductModel):
        attempts=0
        def chat(self,*args,**kwargs):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, *args, **kwargs)
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kwargs.get('tools')):
                return super().chat(*args,**kwargs)
            if not is_publication_review(kwargs.get('system','')):
                self.attempts+=1
                if self.attempts==1:return Response(text='<｜｜DSML｜｜tool_calls><｜｜DSML｜｜invoke name="run_python">')
            return super().chat(*args,**kwargs)
    model=Recovering('先明确分析目标和可观察变量。',None,None,None,[],authorization_permissions='none')
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='说明分析方法')
    events=list(loop.stream_turn('说明分析方法'))
    body=''.join(e['text'] for e in events if e['type']=='text_delta')
    assert model.attempts==2 and '分析目标' in body and 'DSML' not in body
    assert loop._turn_finalization_recovery_used
    assert not [e for e in events if e['type'] in {'error','tool_result'}]
    assert len(loop.context.analysis_state.accepted_answers)==1 and len(model.audit_requests)==1
    from data_agent.agent.publication.accepted_answers import read_answer
    accepted=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert accepted['body']==body and accepted['audit_status']=='reviewed'
    assert [r['text'] for r in model.audit_requests[0]['parts'].values() if r['kind']=='request']==['说明分析方法']
    assert not accepted['source_snapshot']['claims']


def test_finalization_tool_markup_recovery_is_bounded(engine):
    from data_agent.llm.client import Response
    from copy import deepcopy
    loop,_=engine;before=deepcopy(loop.context.analysis_state.tool_receipts)
    class Invalid:
        attempts=0
        def chat(self,**kwargs):
            self.attempts+=1
            assert not is_publication_review(kwargs.get('system',''))
            return Response(text='<｜｜DSML｜｜tool_calls>')
    from tests.support.execution_authorization import FixedAuthorizationClient
    client=Invalid();loop.client=client
    loop.auxiliary_llm_client=FixedAuthorizationClient(permitted='none')
    declare_review_original(loop,original='解释分析方法，不执行新计算。')
    result=loop.run_turn_structured('解释分析方法，不执行新计算。')
    assert client.attempts==2 and loop._turn_finalization_recovery_used
    assert not loop.context.analysis_state.accepted_answers
    assert loop.context.analysis_state.tool_receipts==before
    assert '<｜｜DSML｜｜tool_calls>' not in result.content


def test_wrap_up_nudge_can_be_disabled(monkeypatch):
    from data_agent.config import get_config

    monkeypatch.setattr(get_config(), "wrap_up_round", None)
    loop = AgentLoop(client=None, session_id="wrap_up_nudge_disabled")
    loop._reset_turn_tracking()
    for round_num in range(1, 12):
        loop._maybe_inject_wrap_up(round_num=round_num)
    assert _wrap_up_count(loop) == 0


def test_wrap_up_nudge_resets_between_turns(monkeypatch):
    from data_agent.config import get_config

    monkeypatch.setattr(get_config(), "wrap_up_round", 1)
    loop = AgentLoop(client=None, session_id="wrap_up_nudge_reset")
    loop._reset_turn_tracking()
    loop._maybe_inject_wrap_up(round_num=1)
    assert _wrap_up_count(loop) == 1
    loop._reset_turn_tracking()
    loop._maybe_inject_wrap_up(round_num=1)
    assert _wrap_up_count(loop) == 2


def test_streaming_turn_wraps_up_long_tool_loops(engine,monkeypatch):
    from data_agent.config import get_config
    from data_agent.llm.client import Response,ToolCall
    from tests.support.publication_runtime import _NativeProductModel
    monkeypatch.setattr(get_config(),'wrap_up_round',2)
    loop,_=engine
    class Model(_NativeProductModel):
        rounds=0
        def chat(self,messages,system='',**kwargs):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kwargs.get('tools'), **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kwargs.get('tools')):
                return super().chat(messages,system=system,**kwargs)
            if not is_publication_review(system):
                self.rounds+=1
                if self.rounds<=2:
                    return Response(tool_calls=[ToolCall('discovery'+str(self.rounds),'tool_search',{'keyword':'describe_dataset' if self.rounds==1 else 'list_data'})])
                self.content='wrap-up visible before round 3: '+str(any('<analysis_wrap_up_guard>' in str(m.get('content','')) for m in messages))
            return super().chat(messages,system=system,**kwargs)
    model=Model('',None,None,None,[],authorization_permissions='none');loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='说明分析步骤')
    events=list(loop.stream_turn('说明分析步骤'))
    body=''.join(e['text'] for e in events if e['type']=='text_delta')
    assert 'wrap-up visible before round 3: True' in body
    assert model.rounds==3 and len(model.audit_requests)==1
    from data_agent.agent.publication.accepted_answers import read_answer
    accepted=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert accepted['body']==body and accepted['audit_status']=='reviewed'
    assert [r['text'] for r in model.audit_requests[0]['parts'].values() if r['kind']=='request']==['说明分析步骤']
    assert not accepted['source_snapshot']['claims']
    assert not [e for e in events if e['type']=='error']
