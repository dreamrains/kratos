"""Original numerical and replay witnesses on the native loop; task projection retired."""
import json as _component_json
from copy import deepcopy
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from tests.support.review_observation import observe_review
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.test_trusted_publication_semantics import engine
def test_actual_rounds_preserve_one_original_and_independent_numeric_delivery(engine, monkeypatch):
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.request_context import ensure_request_root, request_source_view
    from data_agent.llm.client import ToolCall
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.rendered_text import has_numeric_literal
    loop,_=engine
    state=loop.context.analysis_state
    original_data=loop.context.workspace.get('orders').copy(deep=True)
    original_request='计算记录数和均值'
    # C17: one canonical question/root. Its independent rows12/mean15 oracle
    # is checked in the existing review, never a second legacy goal owner.
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','request_id':'workflow-original','content':original_request})
    loop._auto_save()
    root=ensure_request_root(loop)
    original_requirement_id=root['id']
    assert len(state.answer_requirements)==1 and root['original_text']==original_request
    assert not root.get('necessary_deliveries') and not root.get('confirmed_necessary_scope')

    def dispatch(current,name,arguments,call_id):
        from tests.support.publication_runtime import kernel_request_frame
        frame=kernel_request_frame(current,[name],original_request)
        before={r['id'] for r in current.context.analysis_state.tool_receipts}
        events=current._invoke_tool(ToolCall(call_id,name,arguments),0,frame)
        assert not [e for e in events if e.get('type') in {'error','tool_issue','suspended'}],events
        new=[r for r in current.context.analysis_state.tool_receipts if r['id'] not in before]
        return new[-1] if new else None

    _record_trust_workflow(session_id=loop.session_id,state=state,dataset='orders',df=original_data,
        applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    ensure_request_root(loop)
    permission=authorize_existing_request(loop,permitted=('describe_dataset',),proposed=[ToolCall('first','describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})])
    assert permission.requests[0]['current_request']['text']==original_request
    root=ensure_request_root(loop)
    assert root['original_text']==original_request
    rows=dispatch(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]},'workflow-rows')
    assert ensure_request_root(loop)['business_requirement_id']==root['id']
    first_snapshot=component_snapshot(loop).as_dict()
    assert [r['id'] for r in first_snapshot['requirements']]==[original_requirement_id]
    assert not state.accepted_answers and not getattr(loop,'_publication_audit_used',False)
    assert any(c['value']==12 and c['target'].get('statistic')=='rows' for c in first_snapshot['claims'])
    assert not any(c['target'].get('statistic')=='mean' for c in first_snapshot['claims'])
    mean=dispatch(loop,'describe_dataset',{'name':'orders','sum_columns':['amount']},'workflow-mean')
    final=component_snapshot(loop).as_dict()
    assert [r['id'] for r in final['requirements']]==[original_requirement_id]
    assert {c['target']['statistic']:c['value'] for c in final['claims']
        if c['target'].get('statistic') in {'rows','mean'}}=={'rows':12,'mean':15.0}
    selected={statistic:next(c for c in final['claims'] if c['target'].get('statistic')==statistic
        and (statistic=='rows' or c['target'].get('metric')=='amount')) for statistic in ('rows','mean')}
    class CompleteWorkflowReview(_NativeProductModel):
        def observe_host_review(self,request):
            super().observe_host_review(request)
            part,=[p for p in request['parts'] if p.get('request_root')]
            # This fixed author checks wiring against the original test oracle;
            # it does not establish natural semantic quality or new method truth.
            assert part['text']==original_request
            assert [row['source_request'] for row in request['requirements'] if row['id']==original_requirement_id]==[original_request]
            assert part['requirement_ids']==[original_requirement_id]
            checks=[]
            for phrase,statistic,value in (('记录数','rows',12),('均值','mean',15.0)):
                start=original_request.index(phrase)
                claim=next(c for c in request['claims'] if c['id']==selected[statistic]['id'])
                assert claim['value']==value and claim['target']['statistic']==statistic
                assert claim['id'] in part['support_refs']
                checks.append({'source':{'start':start,'end':start+len(phrase)},
                    'kind':'result','outcome':'satisfied','support_refs':[claim['id']],
                    'reason':'Frozen original question oracle; actual same-source native measurement is retained.'})
            self.coverage_checks=deepcopy(checks)


    reviewer=CompleteWorkflowReview('',None,None,{},[],expected_root_kind='result',
        expected_result_available=True,authorization_permissions='none')
    loop.auxiliary_llm_client=reviewer
    from tests.support.publication_runtime import declare_review_original
    declare_review_original(loop,original=original_request)
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[original_requirement_id],
        'parts':[{'kind':'claim','ref':selected[statistic]['id']} for statistic in ('rows','mean')]}]})
    with observe_review(reviewer):
        body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(raw).get('sections', []),
            selected={('claim',claim['id']):[original_requirement_id] for claim in selected.values()})
    assert len(reviewer.host_review_requests)==1
    assert error is None and len(reviewer.audit_requests)==1
    assert not reviewer.authorization_requests
    assert has_numeric_literal(body,12) and has_numeric_literal(body,15.0)
    assert persist_component_answer(loop,{'role':'assistant'},body) is None
    assert len(state.accepted_answers)==1
    answer=read_answer(loop.session_id,state.accepted_answers[0])
    assert answer['body']==body and answer['audit_status']=='reviewed'
    assert len(answer['requirement_outcomes'])==1
    assert answer['requirement_outcomes'][0]['requirement_id']==original_requirement_id
    assert answer['requirement_outcomes'][0]['status']=='answered'
    retained_checks=[check for trace in answer['render_trace'] for check in trace.get('obligation_checks',[])]
    assert len(reviewer.coverage_checks)==2  # Two independent original numerical witnesses remain.
    assert retained_checks and all(c['outcome']=='satisfied' for c in retained_checks)
    for expected in reviewer.coverage_checks:
        assert any(actual['source']['start']<=expected['source']['start']<expected['source']['end']<=actual['source']['end']
            and set(expected['support_refs'])<=set(actual['support_refs']) for actual in retained_checks)
    assert {ref for check in retained_checks for ref in check['support_refs']}=={c['id'] for c in selected.values()}
    assert {trace['ref'] for trace in answer['render_trace']
        if trace['kind']=='claim' and trace['disposition']=='accepted'}=={c['id'] for c in selected.values()}
    assert len(state.answer_requirements)==1 and state.answer_requirements[0]['id']==original_requirement_id
    assert not state.answer_requirements[0].get('necessary_deliveries')
    assert not state.answer_requirements[0].get('confirmed_necessary_scope')


def test_python_workflow_outputs_remain_replayable_without_professional_completion(engine):
    """The original Python branch gets its own fresh, authoritative context."""
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.request_context import ensure_request_root, request_source_view
    from data_agent.agent.publication.products import collect_products
    from data_agent.llm.client import ToolCall
    from data_agent.tools.data_io import _record_trust_workflow
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine
    state=loop.context.analysis_state
    original_request='计算记录数和均值'
    original_data=loop.context.workspace.get('orders').copy(deep=True)
    # The two original programs remain real, replayable outputs, without
    # replacing a completed positive case's active synthesis context.
    first_arguments={"inputs":["orders"],"outputs":[{"key":"record_count","kind":"table"}],"code":"result={'record_count':{'rows':int(len(get_dataset('orders')))}}"}
    second_arguments={"inputs":["orders"],"outputs":[{"key":"mean_amount","kind":"table"}],"code":"result={'mean_amount':{'mean':float(get_dataset('orders')['amount'].mean())}}"}
    _record_trust_workflow(session_id=loop.session_id,state=state,dataset='orders',df=original_data,
        applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','request_id':'workflow-python-original','content':original_request})
    loop._auto_save()
    loop._prepare_analysis_turn(original_request)  # Actual per-turn discovery and physical budget owner.
    ensure_request_root(loop)
    permission=authorize_existing_request(loop,permitted=('tool_search','run_python'),proposed=[ToolCall('first-python','run_python',first_arguments)])
    assert permission.requests[0]['current_request']['text']==original_request
    def dispatch(name,arguments,call_id):
        from tests.support.publication_runtime import kernel_request_frame
        frame=kernel_request_frame(loop,[name],original_request)
        before={r['id'] for r in state.tool_receipts}
        events=loop._invoke_tool(ToolCall(call_id,name,arguments),0,frame)
        assert not [e for e in events if e.get('type') in {'error','tool_issue','suspended'}],events
        new=[r for r in state.tool_receipts if r['id'] not in before]
        return new[-1] if new else None
    dispatch('tool_search',{'keyword':'run_python'},'python-discovery')
    for arguments,expected,key in ((first_arguments,{'rows':12},'record_count'),
                                   (second_arguments,{'mean':15.0},'mean_amount')):
        receipt=dispatch('run_python',arguments,'python-'+key)
        assert receipt and receipt['arguments']==arguments
        _,_,raw,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
        assert raw['result_data']=={key:expected}
        assert raw['dataset_reads']==raw['inputs']==['orders'] and raw['outputs']==arguments['outputs']
        assert raw['replay']['contract_version']=='sandbox_replay.v1' and raw['replay']['code']==arguments['code']
        assert 'task_id' not in receipt and 'plan_id' not in receipt
    claims,_,_,_,effects=collect_products(state,loop.session_id)
    assert {c['basis_refs'][0]['result_path'][-1]:c['value'] for c in claims}=={
        'record_count':{'rows':12},'mean_amount':{'mean':15.0}}
    assert all(c['target']['completion_gap']['status']=='evidence_insufficient' for c in claims)
    assert len([e for e in effects if e['action']=='run_python'])==2
    assert not state.accepted_answers
