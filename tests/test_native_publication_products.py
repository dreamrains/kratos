import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
"""Native product identity, exact delivery binding, and requested output size."""

import json
from copy import deepcopy

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA, encode

from tests.support.audit_return import bind as _bind_review
from tests.support.native_publication_cases import _s1_register, _save_native_case_observation
from tests.support.publication_runtime import native_operation_request, native_tool_receipt
from tests.support.rendered_text import has_number, table_rows, visible_text
from tests.test_trusted_publication_semantics import engine, execute


@pytest.mark.parametrize("tool,args,key",[
    ("curve_fitting",{"name":"orders","x_col":"x","y_col":"amount"},"points"),
    ("transform_data",{"name":"orders","operation":"group_aggregate","group_by":["group"],"aggregations":[{"column":"amount","functions":["sum"]}]},"measurement_records"),
    ("run_python",{"code":"df=get_dataset('orders'); result={'sum':float(df['amount'].sum())}","purpose":"current total","inputs":["orders"],"outputs":[{"key":"sum","kind":"measurement"}]},"result_data"),
    ("analyze_time_series",{"name":"orders","date_col":"day","value_col":"amount"},"statistics"),
    ("top_n",{"name":"orders","sort_by":"amount","n":12},"records"),
    ("distribution_analysis",{"name":"orders","columns":"amount"},"amount"),
    ("forecast",{"name":"orders","target_col":"amount","date_col":"day","periods":3},"forecast"),
])
def test_actual_family_keeps_original_complete_measurements(engine,tool,args,key):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    loop.context.workspace.add("orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30),"x":range(1,31),"amount":range(1,31),"group":["A","B","C"]*10}))
    rid,result=execute(loop,tool,args)
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    path=[key,"sum"] if tool=="run_python" else [key]
    selected=next(c for c in claims if c["basis_refs"][0]["result_path"]==path)
    assert selected["value"]==(result[key]["sum"] if tool=="run_python" else result[key]) and selected["unit"] is None
    assert selected["target"]["dataset"]=="orders"
    if tool=="top_n": assert len(selected["value"])==12
    if tool=="transform_data": assert sum(row["amount_sum"] for row in selected["value"])==465
    if tool=="run_python": assert selected["value"]==465 and result[key]=={"sum":465}
    if tool=="curve_fitting": assert len(selected["value"])==30 and len(result["fits"])==3
    if tool=="forecast": assert result["parameters"]["backtest_scheme"]=="ordered_holdout" and len(selected["value"])==3


@pytest.mark.parametrize("fault",[None,"wrong_dataset","wrong_metric","wrong_window","wrong_method"])
def test_typed_requirement_binding_never_guesses_from_repeated_numbers(engine,fault):
    from tests.test_trusted_publication_runtime import request
    loop,_=engine
    loop.context.workspace.add("other",pd.DataFrame({"amount":[60,120]}))
    scope={"datasets":["orders"],"metrics":["amount"],"parameters":{"period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"}}
    if fault=="wrong_dataset":scope["datasets"]=["other"]
    if fault=="wrong_metric":scope["metrics"]=["cost"]
    if fault=="wrong_window":scope["parameters"]["period_a"]="2026-08-01~2026-08-06"
    specs=[{"kind":"forecast","scope":scope}] if fault=="wrong_method" else [{"kind":"measurement","scope":dict(scope,quantity=q)} for q in ["sum","difference","relative_change"]]
    request(loop,"比较当前 amount 两期变化",specs)
    execute(loop,"compare_periods",{"name":"orders","date_col":"day","metrics":"amount","period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"})
    row=component_snapshot(loop).as_dict()["requirements"][0]
    assert row["id"]==loop.context.analysis_state.answer_requirements[0]["id"]
    if fault:
        assert row["claim_ids"]==[]
        assert row["gap"]["status"]==("failed" if fault in {"wrong_dataset","wrong_window"} else "not_computed")
        if fault in {"wrong_dataset","wrong_window"}:assert "product_scope_mismatch" in row["gap"]["reason"]
    else:assert len(row["claim_ids"])==4 and row["gap"] is None


@pytest.mark.parametrize("rate,expected",[(.051,1142.4),(.01417,317.408)])
def test_registered_python_product_uses_original_operands_and_model_cannot_replace_value(engine,rate,expected):
    from data_agent.agent.publication import runtime, turns
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response, ToolCall
    from tests.support.publication_runtime import native_terminal_draft
    from data_agent.tools.data_io import _record_trust_workflow
    loop,_=engine
    loop.context.workspace.add("orders",pd.DataFrame({"users":[22400],"rate":[rate]}))
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='orders',
        df=loop.context.workspace.get('orders'),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    code="df=get_dataset('orders'); result={'users':int(df['users'].iloc[0]),'rate':float(df['rate'].iloc[0]),'product':float(df['users'].iloc[0]*df['rate'].iloc[0])}"
    args={"code":code+"\nresult={'calculation':result}","purpose":"original product","inputs":["orders"],"outputs":[{"key":"calculation","kind":"table"}]}
    native_operation_request(loop,'Compute product of current operands',['start_analysis','run_python'],
        proposed=[ToolCall('numeric-start','start_analysis',{'datasets':['orders']}),ToolCall('numeric-product','run_python',args)])
    started,selection=native_tool_receipt(loop,'automatic','start_analysis',{'datasets':['orders']})
    assert started and selection['status']=='started'
    rid,result=native_tool_receipt(loop,'automatic','run_python',args)
    assert rid and result['result_data_status']=='available'
    snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    claim=next(c for c in snapshot.as_dict()["claims"] if c["basis_refs"][0]["receipt_id"]==rid)
    assert claim["value"]["users"]==22400 and claim["value"]["rate"]==rate
    assert claim["value"]["product"]==pytest.approx(expected,abs=1e-10)
    assert claim["unit"] is None
    runtime.publication_prompt(loop)
    frame=turns.RequestFrame.capture(loop,tools=loop._tools_for_current_round())
    loop._active_request_frame=frame
    bad={'content':[],'value':11400 if rate==.051 else 3200}
    response=Response(tool_calls=[ToolCall('numeric-value-override','submit_answer',bad)])
    response.request_frame=frame
    before=deepcopy(loop.context.analysis_state.tool_receipts)
    # The actual offered terminal accepts product slots, never model values.
    with pytest.raises(ContractError) as rejected:turns.prepare_terminal_draft(loop,response)
    assert rejected.value.code=='typed_terminal_schema' and rejected.value.path==['value']
    assert response.tool_calls[0].arguments==bad and loop.context.analysis_state.tool_receipts==before
    body,error=runtime.publish(loop,native_terminal_draft(loop,product_refs=[('claim',claim['id'])]));assert error is None
    assert loop._accepted_answer["source_snapshot"]["claims"][0]["value"]["product"]==pytest.approx(expected,abs=1e-10)
    assert all(has_number(body, key, value) for key, value in claim["value"].items()) and not getattr(loop,"_turn_finalization_recovery_used",False)


@pytest.mark.parametrize("tool,args,keys",[
    ("preview_data",{"name":"orders","n":7},["data","shape"]),
    ("quick_profile",{"name":"orders"},["shape","columns"]),
    ("detect_data_quality",{"name":"orders"},["issues","total_issues"]),
    ("correlation_analysis",{"name":"orders","columns":"x,amount"},["columns_analyzed","high_correlations"]),
    ("segmentation_analysis",{"name":"orders","features":"x,amount","n_clusters":3},["clusters","total_samples"]),
    ("cohort_analysis",{"name":"orders","user_col":"user","time_col":"day"},["cohorts","right_censoring"]),
    ("contribute_decomposition",{"name":"orders","metric":"amount","dimension":"group","date_col":"day","period_a":"2026-09-01~2026-09-20","period_b":"2026-09-21~2026-10-10"},["decomposition","total_change"]),
    ("funnel_analysis",{"name":"orders","mode":"aggregate","step_col":"step","count_col":"count","steps":"view,buy"},["steps"]),
    ("ab_test",{"name":"orders","group_col":"group","metric_col":"amount","method":"ttest"},["groups","test"]),
    ("classification",{"name":"orders","target_col":"class","features":"x","method":"rf","cv_folds":3},["metrics","feature_importance","train_size","test_size","cv"]),
    ("regression_analysis",{"name":"orders","target_col":"amount","features":"x","method":"gbrt","cv_folds":3},["metrics","feature_importance","train_size","test_size","cv"]),
    ("causal_analysis",{"name":"orders","treatment_col":"treat","outcome_col":"amount","time_col":"period","method":"did"},["did_effect","ci_95","group_means"]),
    ("shap_analysis",{"name":"orders","target_col":"amount"},["shap_importance","model_identity"]),
    ("attribution_analysis",{"name":"orders","target_col":"amount","features":"x"},["estimates"]),
    ("what_if_simulation",{"name":"orders","mode":"sensitivity","metric":"amount","dimension":"group","change_pct":10},["baseline","projected","impact","breakdown"]),
    ("synthesize_time_series",{"datasets":"orders,other","date_col":"day","metrics":"orders:amount,other:amount"},["aligned_rows","coverage","source_identities"]),
])
def test_remaining_actual_families_publish_original_results_and_current_sources(engine,tool,args,keys):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_trusted_publication_runtime import request,draft
    from data_agent.session.history import load_session
    loop,_=engine
    from tests.support.publication_runtime import _NativeProductModel
    # This is a fact/source mechanism oracle, not a natural semantic test.
    # Provide its original one-review dependency explicitly for this case.
    loop.auxiliary_llm_client=_NativeProductModel('fixed fact verification',None,None,{},[])
    frame=pd.DataFrame({"day":list(pd.date_range("2026-09-01",periods=40))*2,"x":list(range(1,41))*2,
        "amount":[2*x+1+(i//40)*5 for i,x in enumerate(list(range(1,41))*2)],"group":["A"]*40+["B"]*40,
        "user":["u"+str(i%10) for i in range(80)],"class":[i%2 for i in range(80)],
        "treat":[0]*40+[1]*40,"period":([0]*20+[1]*20)*2,"step":(["view"]*20+["buy"]*20)*2,"count":[2]*20+[1]*20+[3]*20+[1]*20})
    loop.context.workspace.add("orders",frame)
    loop.context.workspace.add("other",frame.iloc[2:-2].copy())
    kind={"preview_data":"table","correlation_analysis":"table","cohort_analysis":"table","segmentation_analysis":"table","contribute_decomposition":"table","funnel_analysis":"table","ab_test":"table","attribution_analysis":"table","classification":"fit","regression_analysis":"fit","what_if_simulation":"scenario","synthesize_time_series":"series"}.get(tool,"measurement")
    scope={"datasets":["orders","other"] if tool=="synthesize_time_series" else ["orders"]}
    if tool=="shap_analysis":
        kind="table";scope.update(metrics=["amount"],parameters={"model_kind":"regression","shap_output":"overall"})
    if kind=="measurement":scope["quantity"]="value"
    if tool=="detect_data_quality":scope.update(quantity="count",parameters={"quality_output":"total_issues"})
    if tool=="contribute_decomposition":scope["parameters"]={"period_a":args["period_a"],"period_b":args["period_b"],"decomposition_date_col":args["date_col"],"decomposition_dimension":args["dimension"],"decomposition_aggregation":args.get("agg_func","sum")}
    declarations=([{"kind":"table","scope":{"datasets":["orders"],"parameters":{"profile_compact":False,"diagnostic_output":key}}} for key in keys]
                  if tool=="quick_profile" else {"kind":kind,"scope":scope})
    request(loop,"交付当前方法的实际结果",declarations)
    if tool=="shap_analysis":
        # Train through the existing registry on this exact current source.
        execute(loop,"regression_analysis",{"name":"orders","target_col":"amount","features":"x","method":"gbrt"})
    rid,result=execute(loop,tool,args)
    assert "error" not in result,result
    snapshot=component_snapshot(loop)
    claims=[c for c in snapshot.as_dict()["claims"] if c["basis_refs"][0]["receipt_id"]==rid]
    paths={tuple(c["basis_refs"][0]["result_path"]):c for c in claims}
    for key in keys:
        assert key in result,(tool,key,result)
        assert (key,) in paths,(tool,key,paths)
        assert paths[(key,)]["value"]==result[key]
    if tool in {"classification","regression_analysis"}:
        assert result["train_size"]+result["test_size"]==80 and result["cv"]["folds"]==3
    if tool=="what_if_simulation":
        assert result["baseline"]["total"]==frame.amount.sum()
        assert result["projected"]["total"]==pytest.approx(frame.amount.sum()*1.1,abs=1e-8)
    if tool=="segmentation_analysis": assert sum(row["size"] for row in result["clusters"])==80
    if tool=="synthesize_time_series":
        assert result["aligned_rows"]==40
        assert set(claims[0]["basis_refs"][0]["data_identities"])=={"orders","other"}
    payload=json.loads(draft(snapshot))
    bound=set(snapshot.as_dict()["requirements"][0]["claim_ids"])
    payload["sections"][0]["parts"]=[part for part in payload["sections"][0]["parts"] if part["ref"] in bound]
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(json.dumps(payload,ensure_ascii=False)).get('sections', []))
    assert error is None
    answer=loop._accepted_answer
    assert answer["issues"]==[]
    assert answer["requirement_outcomes"][0]["status"]=="answered",answer["requirement_outcomes"]
    accepted={t["ref"] for t in answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
    assert accepted==bound  # Professional body closes the requested deliveries.
    assert {c["id"] for c in claims}.issubset({c["id"] for c in answer["source_snapshot"]["claims"]})  # Full method/provenance remains inspectable.
    # Persist through the same existing runtime CAS/manifest transaction.
    assert persist_component_answer(loop,{"role":"assistant"},answer["body"]) is None
    message=load_session(loop.session_id)["messages"][-1]
    stored=read_answer(loop.session_id,message["answer_ref"])
    assert stored["body"]==message["content"]==answer["body"]
    assert stored["source_snapshot"]["claims"]==snapshot.as_dict()["claims"]


def test_actual_preview_preserves_original_integer_float_and_null(engine):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    value=1.1234567890123457
    loop.context.workspace.add("orders",pd.DataFrame({"integer":[9_000_000_000_000_000_001],"value":[value],"missing":[None]}))
    rid,result=execute(loop,"preview_data",{"name":"orders","n":1})
    assert result["data"]==[{"integer":9_000_000_000_000_000_001,"value":value,"missing":None}]
    claim=next(c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0] if c["basis_refs"][0]["result_path"]==["data"])
    assert claim["value"]==result["data"] and claim["unit"] is None


def _oversized_program_output_case(engine,tmp_path):
    # One canonical business root; actual native admission owns execution.
    import hashlib
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.test_native_business_contracts import seed
    from data_agent.llm.client import ToolCall
    loop,cfg=engine;seed(loop)
    original='保留超大分组及最后必答组'
    args={'code':"df=get_dataset('orders'); result={'first':int(df['amount'].sum()),'oversized_group':['detail-'+str(i)+'x'*210 for i in range(280)],'last_required_group':{'name':'final','amount':999}}; result={'report':result}",
        'purpose':'original bounded group output','inputs':['orders'],'outputs':[{'key':'report','kind':'table'}]}
    root=native_operation_request(loop,original,['start_analysis','run_python'],proposed=[
        ToolCall('oversized-start','start_analysis',{'datasets':['orders']}),ToolCall('oversized-program','run_python',args)])
    started,selection=native_tool_receipt(loop,'automatic','start_analysis',{'datasets':['orders']})
    assert started and selection.get('status')=='started',selection
    rid,result=native_tool_receipt(loop,'automatic','run_python',args)
    state=loop.context.analysis_state
    _save_native_case_observation(tmp_path,loop,'python-dispatch',original=original,root=root,
        receipt_id=rid,result=result,receipts=state.tool_receipts)
    assert rid and result['result_data_status']=='available',result
    assert [r['id'] for r in state.answer_requirements if r.get('request_root')]==[root['id']]
    receipt=next(r for r in state.tool_receipts if r['id']==rid)
    assert receipt['request_requirement_id']==root['id'] and root['id'] in receipt['requirement_ids']
    raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert receipt['detail_ref']['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    assert json.loads(raw)==result and result['replay']['code']==args['code']
    assert result['replay']['code_sha256']==hashlib.sha256(args['code'].encode()).hexdigest()
    assert result['inputs']==['orders'] and result['outputs']==args['outputs']
    assert result['dataset_read_identities']==receipt['data_identities']=={'orders':loop.context.workspace.get_data_identity('orders')}
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    _save_native_case_observation(tmp_path,loop,'python-effect',effect=effect)
    assert effect['object']['kind']=='program_output' and not effect.get('completion_gap')
    assert effect['details']['outputs']['report']==result['result_data']['report']
    host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    _save_native_case_observation(tmp_path,loop,'python-host',host=host.as_dict())
    claim=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid
        and c['basis_refs'][0]['result_path']==['result_data','report'])
    assert claim['target']['completion_gap']['status']=='evidence_insufficient'
    assert len(host.as_dict()['requirements'])==1
    return loop,original,root,rid,result,host,claim,effect


def _oversized_program_review(request,original,*,professional=False):
    # Only public review fields and independently frozen original values.
    from tests.support.audit_return import document
    expected={'first':180,'oversized_group':['detail-'+str(i)+'x'*210 for i in range(280)],
        'last_required_group':{'name':'final','amount':999}}
    reports=[c for c in request['claims'] if c['target'].get('tool')=='run_python' and c['value']==expected]
    assert len(reports)==1,request['claims']
    report=reports[0];assert report['target']['completion_gap']['status']=='evidence_insufficient'
    effects=[e for e in request['answer_context']['effects'] if e['action']=='run_python'
        and e['object']['kind']=='program_output']
    assert len(effects)==1 and effects[0]['details']['outputs']=={'report':expected}
    assert not effects[0].get('completion_gap')
    assert len(request['parts'])==1
    part=request['parts'][0];assert part.get('request_root') and part['text']==original
    assert effects[0]['id'] in part['support_refs']
    assert (report['id'] in part['support_refs']) is professional
    source={'start':0,'end':len(original)}
    checks=([{'source':source,'kind':'result','outcome':'satisfied','support_refs':[report['id']],
        'reason':'Deliberately overclaim a professional result from complete custom output.'}] if professional else [
        {'source':source,'kind':'operation','outcome':'satisfied','support_refs':[effects[0]['id']],
         'reason':'The actual registered program-output effect proves execution only.'},
        {'source':source,'kind':'presentation','outcome':'satisfied','support_refs':[report['id']],
         'reason':'All frozen original groups and final value are retained as program output.'}])
    wire=document(request,[{'part_id':part['part_id'],'disposition':'accept',
        'reason':'Exact program execution and complete presentation; professional proof remains separate.',
        'evidence_refs':[report['id'],effects[0]['id']]}])
    if professional:
        # The current reviewer cannot classify an original duty as a result.
        # Also challenge the independent result owner with the same raw output
        # so this is more than a retired-field protocol test.
        from data_agent.agent.publication.live_review import require_obligation_checks
        from data_agent.agent.publication.review_contract import decision_slots
        from data_agent.agent.publication.contracts import ContractError
        root=deepcopy(part);root.pop('unsettled_ranges',None)
        with pytest.raises(ContractError) as refused:
            require_obligation_checks(request,root,{'disposition':'accept','obligation_checks':checks},
                                      {part['part_id']:part},{})
        assert refused.value.code=='audit_obligation_result'
        slot, = decision_slots(request)
        wire['decisions'][slot]['obligation_checks']=checks
    return _bind_review(request,wire)


def test_original_oversized_required_group_remains_complete_in_model_context(engine,tmp_path):
    # VP-E05 / CP-AC12 / decision50: full program output, not professional proof.
    from data_agent.agent.publication.service import PublicationService
    loop,original,root,rid,result,host,claim,effect=_oversized_program_output_case(engine,tmp_path)
    assert claim['value']['first']==180 and len(claim['value']['oversized_group'])==280
    assert claim['value']['last_required_group']=={'name':'final','amount':999}
    prompt=_publication_owner.publication_prompt(loop)
    from data_agent.llm.request_policy import resolve_request_budget
    from data_agent.config import get_config
    cfg=get_config();policy=resolve_request_budget(cfg.model_id,cfg,cfg.max_tokens)
    assert policy.admit([{"role":"system","content":prompt}]+loop.messages)["tokens"]<=policy.input_allowance
    context=json.loads(prompt.split('</accepted_answer_contract>\n',1)[1])
    assert 'snapshot_digest' not in context
    from data_agent.agent.publication.turns import RequestFrame
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
    assert json.loads(frame.view_json)==context
    projected=next(dict(zip(context['claim_fields'],row)) for row in context['claims']
        if dict(zip(context['claim_fields'],row))['id']==claim['id'])
    assert projected['id']==claim['id'] and projected['value']==claim['value']
    assert context['catalog_context']['scopes'][projected['scope_ref']]==claim['scope']
    assert context['catalog_context']['limitations'][projected['limitations_ref']]==claim['limitations']
    assert 'value_refs' not in context and 'value_ref' not in context['claim_fields']
    audits=[]
    def review(request):
        audits.append(request)
        _save_native_case_observation(tmp_path,loop,'python-review-input-'+str(len(audits)),review_input=request)
        return _oversized_program_review(request,original)
    proposal=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[root['id']],
        'parts':[{'kind':'effect','ref':effect['id']}]}]})
    answer=compose_component(PublicationService(host,auditor=review), sections=_component_json.loads(proposal).get('sections', []),
        selected={('effect',effect['id']):[root['id']]}).as_dict()
    _save_native_case_observation(tmp_path,loop,'published-answer',answer=answer,review_inputs=audits)
    assert len(audits)==1 and not answer['issues']
    retained=next(c for c in answer['source_snapshot']['claims'] if c['id']==claim['id'])
    assert retained['value']==result['result_data']['report'] and retained['target']['completion_gap']==claim['target']['completion_gap']
    shown=visible_text(answer['body'])
    assert all(value in shown for value in ['detail-'+str(i)+'x'*210 for i in range(280)])
    output,_=json.JSONDecoder().raw_decode(shown[shown.index('{'):])
    assert output=={'report':{'first':180,'oversized_group':['detail-'+str(i)+'x'*210 for i in range(280)],
                             'last_required_group':{'name':'final','amount':999}}}
    assert answer['requirement_outcomes']==[{'requirement_id':root['id'],'source_turn':root['source_message_ref'],'status':'answered','reason':''}]


def test_original_python_output_cannot_satisfy_professional_result_review(engine,tmp_path):
    from data_agent.agent.publication.service import PublicationService
    loop,original,root,rid,result,host,claim,effect=_oversized_program_output_case(engine,tmp_path)
    audits=[]
    def overclaim(request):
        audits.append(request)
        _save_native_case_observation(tmp_path,loop,'python-review-input-'+str(len(audits)),review_input=request)
        return _oversized_program_review(request,original,professional=True)
    proposal=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[root['id']],
        'parts':[{'kind':'effect','ref':effect['id']},{'kind':'claim','ref':claim['id']}]}]})
    answer=compose_component(PublicationService(host,auditor=overclaim), sections=_component_json.loads(proposal).get('sections', []),
        selected={('claim',claim['id']):[root['id']],('effect',effect['id']):[root['id']]}).as_dict()
    _save_native_case_observation(tmp_path,loop,'published-answer',answer=answer,review_inputs=audits)
    assert len(audits)==1 and any(issue['code']=='invalid_fields' for issue in answer['issues'])
    assert all(row['status']!='answered' for row in answer['requirement_outcomes'])
    retained=next(c for c in answer['source_snapshot']['claims'] if c['id']==claim['id'])
    assert retained['value']==result['result_data']['report'] and retained['target']['completion_gap']['status']=='evidence_insufficient'
    assert all('detail-'+str(i)+'x'*210 in visible_text(answer['body']) for i in range(280))


def test_model_metadata_overflow_preserves_host_facts_and_marks_open_work_unassessed(engine):
    from data_agent.llm.request_policy import RequestCapacityError, resolve_request_budget
    from copy import copy
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_runtime import request,draft
    loop,cfg=engine
    request(loop,'当前合计并解释',{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}})
    loop.context.analysis_state.answer_requirements[-1]['purposes']=['interpretation']
    execute(loop,'describe_dataset',{'name':'orders'})
    host=component_snapshot(loop)
    tiny=copy(cfg);tiny.model_max_input_tokens=1
    with pytest.raises(RequestCapacityError) as failure:
        resolve_request_budget(cfg.model_id,tiny,cfg.max_tokens).admit(
            [{'role':'system','content':encode(host.as_dict())}])
    assert failure.value.code=='request_context_capacity'
    issue={'code':'publication_context_size','reason':str(failure.value)}
    audits=[]
    answer=compose_component(PublicationService(host,auditor=lambda request:audits.append(request),model_view_issue=issue), sections=_component_json.loads(draft(host)).get('sections', [])).as_dict()
    assert not audits and answer['issues'][0]['code']=='publication_context_size'
    assert answer['source_snapshot']==host.as_dict()
    assert answer['requirement_outcomes'][0]['status']=='partial'
    assert str(failure.value) in answer['requirement_outcomes'][0]['reason']
    assert {t['ref'] for t in answer['render_trace'] if t['kind']=='claim'}==set(host.as_dict()['requirements'][0]['claim_ids'])


def test_model_written_copy_is_exploratory_and_cannot_impersonate_uploaded_source(engine,tmp_path):
    from data_agent.tools.data_io import load_data
    from data_agent.tools.data_io import export_data
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.session.history import load_canonical_history
    from tests.test_trusted_publication_runtime import request
    loop,cfg=engine
    source=tmp_path/'original.csv'
    source.write_text('amount\n10\n20\n',encoding='utf-8')
    assert 'Error:' not in load_data(str(source),name='uploaded')
    original=loop.context.workspace.get_data_identity('uploaded')
    assert 'Error' not in export_data('uploaded','output/copy.csv')
    loaded=load_data('output/copy.csv',name='copy')
    copied=loop.context.workspace.get_data_identity('copy')
    assert original['fingerprint']==copied['fingerprint']
    assert original['version_id']!=copied['version_id']
    assert copied['source_origins'][0]['kind']=='session_generated'
    assert original['version_id'] not in copied['ancestor_version_ids']
    assert '探索' in loaded
    request(loop,'合计原上传金额',{'kind': 'measurement', 'scope': {'datasets': ['uploaded'], 'metrics': ['amount'], 'quantity': 'sum'}})
    state=loop.context.analysis_state
    before=encode(state.answer_requirements);revision=state.requirement_revision
    assert encode(state.answer_requirements)==before and state.requirement_revision==revision
    loop.prepare_for_bound_upload()  # Isolated receipt proof only; no business adoption or tool read grant.
    rid,_=execute(loop,'describe_dataset',{'name':'copy'})
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    total=next(c for c in claims if c.get('target',{}).get('statistic')=='sum')
    assert total['value']==30 and any('会话生成文件' in limit for limit in total['limitations'])
    from data_agent.agent.publication.deliveries import catalogue, matches
    row=next(r for r in catalogue(claims) if r['id']==total['id'])
    requirement=state.answer_requirements[-1]
    assert not matches(requirement['necessary_deliveries'][0],row,requirement['source_data_identities'],explicit=True)
    assert total['basis_refs'][0]['data_identities']['copy']['source_origins']==copied['source_origins']
    loop.context.workspace.save_meta(loop.session_id)
    from data_agent.session.workspace_metadata import workspace_metadata_datasets
    metadata=workspace_metadata_datasets(json.loads((cfg.sessions_resolved/loop.session_id/'workspace_meta.json').read_text(encoding='utf-8')))
    assert metadata['copy']['data_identity']==copied


@pytest.mark.parametrize("product",["mean","forecast"])
def test_s1_actual_prebound_business_product_reaches_visible_answer(engine,product):
    from tests.test_trusted_publication_runtime import draft
    loop,_=engine
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[])
    loop.context.workspace.add("orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30),"amount":range(1,31)}))
    scope={"datasets":["orders"],"metrics":["amount"]}
    scope.update({"quantity":"mean"} if product=="mean" else {"parameters":{"forecast_periods":3}})
    plan=_s1_register(loop,"交付amount均值" if product=="mean" else "交付amount未来三期预测",[{"kind":"measurement" if product=="mean" else "forecast","scope":scope}])
    rid,result=execute(loop,"distribution_analysis" if product=="mean" else "forecast",{"name":"orders","columns":"amount"} if product=="mean" else {"name":"orders","target_col":"amount","date_col":"day","periods":3})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    assert receipt["plan_sha256"]==plan["plan_sha256"] and receipt["step_id"]=="s1_0"
    snapshot=component_snapshot(loop); req=snapshot.as_dict()["requirements"][0]
    assert req["gap"] is None,req
    claims=[c for c in snapshot.as_dict()["claims"] if c["id"] in req["claim_ids"]]
    if product=="mean": assert [c["value"] for c in claims]==[15.5]
    else:
        assert len(claims)==1
        assert [float(row["yhat"]) for row in claims[0]["value"]]==pytest.approx([31,32,33],abs=1e-8)
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    assert error is None and loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert all(str(v) in body for v in ([15.5] if product=="mean" else [31,32,33]))


def test_s1_factual_step_with_open_obligation_unlocks_real_dependent_calculation(engine):
    from data_agent.session.task_manager import task_manager
    from tests.test_trusted_publication_runtime import draft
    loop,_=engine
    _s1_register(loop,"记录数、解释与amount均值",[
        {"kind":"measurement","scope":{"datasets":["orders"],"quantity":"rows"}},
        {"kind":"interpretation","scope":{"datasets":["orders"]}},
        {"kind":"measurement","scope":{"datasets":["orders"],"metrics":["amount"],"quantity":"mean"}},
    ],dependencies=True)
    execute(loop,"describe_dataset",{"name":"orders"})
    tasks=task_manager.list_active_for_scope(session_id=loop.session_id)
    assert next(t for t in tasks if t["step_id"]=="s1_0")["status"]=="completed",tasks
    assert next(t for t in tasks if t["step_id"]=="s1_1")["status"]=="in_progress",tasks
    execute(loop,"distribution_analysis",{"name":"orders","columns":"amount"})
    snapshot=component_snapshot(loop)
    assert snapshot.as_dict()["requirements"][0]["open_purposes"]==["interpretation"]
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    assert error is None and loop._accepted_answer["requirement_outcomes"][0]["status"]=="partial"


@pytest.mark.parametrize("save_failure",[False,True])
def test_s1_real_append_keeps_prior_receipt_and_cannot_backfill_new_product(engine,monkeypatch,save_failure):
    from copy import deepcopy
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.agent.publication.products import collect_products
    from data_agent.session.task_manager import task_manager
    loop,_=engine
    _s1_register(loop,"amount均值及必要原表",[{"kind":"measurement","scope":{"datasets":["orders"],"metrics":["amount"],"quantity":"mean"}}])
    rid,_=execute(loop,"distribution_analysis",{"name":"orders","columns":"amount"})
    state=loop.context.analysis_state;before=deepcopy(state.tool_receipts)
    original=deepcopy(state.answer_requirements[0]["necessary_deliveries"])
    plan=deepcopy(state.analysis_plan);plan["requirement_revision"]=state.requirement_revision
    plan["method_plan"][0]["required_deliveries"]=[{"id":d["id"]} for d in original]+[{"requirement_id":state.answer_requirements[0]["id"],"kind":"table","label":"Amount distribution table","scope":{"datasets":["orders"],"metrics":["amount"]}}]
    if save_failure:
        saved=deepcopy((state.answer_requirements,state.requirement_revision,state.analysis_plan))
        task_bytes={p.name:p.read_bytes() for p in task_manager.dir.glob("*.json")}
        monkeypatch.setattr(state,"save",lambda: (_ for _ in ()).throw(OSError("append save failed")))
        from data_agent.tools.analysis_flow import commit_analysis_plan
        with pytest.raises(OSError,match='append save failed'):commit_analysis_plan(plan)
        assert (state.answer_requirements,state.requirement_revision,state.analysis_plan)==saved
        assert state.tool_receipts==before
        assert {p.name:p.read_bytes() for p in task_manager.dir.glob("*.json")}==task_bytes
        return
    from data_agent.tools.analysis_flow import commit_analysis_plan
    response=commit_analysis_plan(plan)
    assert "error" not in response,response
    assert state.tool_receipts==before
    additions=state.answer_requirements[0]["delivery_additions"]
    assert additions[-1]["retained_ids"]==[original[0]["id"]] and len(additions[-1]["added_ids"])==1
    new_id=additions[-1]["added_ids"][0]
    claims,artifacts,gaps,_,effects=collect_products(state,loop.session_id)
    projection=project_deliveries(state.answer_requirements,claims,artifacts,product_gaps=gaps)[1]
    assert projection[original[0]["id"]]["gap"] is None
    assert projection[new_id]["gap"]["status"]=="not_computed"
    task=next(t for t in task_manager.list_active_for_scope(session_id=loop.session_id) if t["step_id"]=="s1_0")
    assert task["status"]=="in_progress"
    execute(loop,"distribution_analysis",{"name":"orders","columns":"amount"})
    assert component_snapshot(loop).as_dict()["requirements"][0]["gap"] is None
    assert state.tool_receipts[0]==before[0]


@pytest.mark.parametrize("fault",["parameter","internal_contract","post_dispatch"])
def test_s1_gap_distinguishes_wrong_product_contract_and_absent_prebinding(engine,monkeypatch,fault):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry
    loop,_=engine
    loop.context.workspace.add("orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30),"amount":range(1,31)}))
    spec={"kind":"forecast","scope":{"datasets":["orders"],"metrics":["amount"],"parameters":{"forecast_periods":3}}}
    _s1_register(loop,"交付未来三期amount",[spec])
    if fault=="post_dispatch":
        args={"name":"orders","date_col":"day","target_col":"amount","periods":3}
        output=registry.execute("forecast",args)
        loop._record_turn_tool_result("forecast",output.summary,args,"without-prebinding",output.data)
        assert loop.context.analysis_state.tool_receipts[-1]["required_delivery_ids"]==[]
    else:
        rid,result=execute(loop,"forecast",{"name":"orders","date_col":"day","target_col":"amount","periods":2 if fault=="parameter" else 3})
    native_calls=[]
    if fault=="internal_contract":
        # Actual original three-period producer output precedes fault injection.
        assert [row['yhat'] for row in result['forecast']]==[31.,32.,33.]
        def broken(context,receipt,result,binding,**kwargs):
            native_calls.append({'session_id':context.session_id,'receipt_id':receipt['id']})
            raise ContractError("result_contract_mismatch","测试原生合同故障")
        # read_products invokes the actual native owner; this witnesses only
        # consumer propagation of that owner's contract failure, not forecasting.
        monkeypatch.setattr("data_agent.agent.publication.native._native_products",broken)
    req=component_snapshot(loop).as_dict()["requirements"][0]
    if fault=="internal_contract":
        assert native_calls and all(c['session_id']==loop.session_id and c['receipt_id']==rid for c in native_calls)
    if fault=="post_dispatch":
        assert req["gap"]["status"]=="not_computed" and not req["claim_ids"]
    else:
        assert req["gap"]["status"]=="failed",req
        assert ("product_scope_mismatch" if fault=="parameter" else "result_contract_mismatch") in req["gap"]["reason"]
        assert "没有实际预测序列" not in req["gap"]["reason"]


def test_large_requested_table_expands_past_64k_tokens_and_hard_limit_never_truncates_rows(engine,monkeypatch):
    from data_agent.agent.publication.runtime import model_publication_context
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.llm.request_policy import count_request_tokens, RequestCapacityError, ONE_SHOT
    from data_agent.llm.client import LLMClient
    from types import SimpleNamespace as NS
    from data_agent.agent.publication.contracts import encode
    loop,cfg=engine
    frame=pd.DataFrame({"amount":range(3000),"label":["字段"*30+str(i) for i in range(3000)]})
    loop.context.workspace.add("orders",frame)
    params={"topn_sort_by":"amount","topn_ascending":False,"topn_n":3000,"topn_columns":["amount","label"],"topn_output":"records"}
    _s1_register(loop,"完整交付3000条原值，不截断",[{"kind":"table","scope":{"datasets":["orders"],"metrics":["amount","label"],"parameters":params}}])
    execute(loop,"top_n",{"name":"orders","n":3000});snapshot=component_snapshot(loop);before=snapshot.as_dict()
    host=snapshot.as_dict()
    rows,projection=project_deliveries(loop.context.analysis_state.answer_requirements,host['claims'],host['artifacts'],effects=host['effects'])
    view=model_publication_context(host,loop.context.analysis_state,host['requirements'][0],rows=rows,projection=projection,
        completed_detail={'claim':set(),'artifact':set(),'effect':set()})
    assert not view.get("model_view_issue")
    assert count_request_tokens(cfg.model_id,[{"role":"system","content":encode(view)}],tokenizer_path=cfg.model_tokenizer)["tokens"]>65536
    values=[dict(zip(view["claim_fields"],r))["value"] for r in view["claims"]]
    records=next(v for v in values if isinstance(v,list))
    assert records==[{"amount":i,"label":"字段"*30+str(i)} for i in reversed(range(3000))]
    calls=[]
    def transport(**kwargs):
        calls.append(kwargs)
        return NS(choices=[NS(message=NS(content='',tool_calls=[]),finish_reason='stop')])
    client=LLMClient(transport=transport,request_policy=ONE_SHOT)
    client.chat([],system=encode(view))
    assert len(calls)==1 and calls[0]['messages'][0]['content']==encode(view)
    monkeypatch.setattr(cfg,'model_max_input_tokens',100)
    with pytest.raises(RequestCapacityError) as failure:client.chat([],system=encode(view))
    assert failure.value.code=='request_context_capacity' and len(calls)==1 and snapshot.as_dict()==before


def test_explanation_context_keeps_nonowned_source_claims_and_all_limits(engine):
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.publication.runtime import model_publication_context
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.deliveries import project_deliveries
    loop,_=engine
    request(loop,"报告当前合计并解释",{"kind":"measurement","scope":{"datasets":["orders"],"metrics":["amount"],"quantity":"sum"}},purposes=["interpretation"])
    execute(loop,"describe_dataset",{"name":"orders"})
    claims=collect_products(loop.context.analysis_state,loop.session_id)[0]
    state=loop.context.analysis_state
    rows,projection=project_deliveries(state.answer_requirements,claims)
    binding={'claim_ids':list(dict.fromkeys(cid for delivery in state.answer_requirements[0]['necessary_deliveries']
        for cid in projection[delivery['id']]['claim_ids'])),'context_claim_ids':[c['id'] for c in claims],
        'open_purposes':['interpretation']}
    snapshot=component_snapshot(loop,bindings={state.answer_requirements[0]['id']:binding});host=snapshot.as_dict()
    view=model_publication_context(host,state,host['requirements'][0],rows=rows,projection=projection,
        completed_detail={'claim':set(),'artifact':set(),'effect':set()})
    needed=set(host["requirements"][0]["context_claim_ids"])
    assert needed-set(host["requirements"][0]["claim_ids"])
    assert needed.issubset({row[0] for row in view["claims"]})
    by_id={c["id"]:c for c in host["claims"]}
    for row in view["claims"]:
        packed=dict(zip(view["claim_fields"],row))
        assert packed["value"]==by_id[packed["id"]]["value"]
        assert view["catalog_context"]["limitations"][packed["limitations_ref"]]==by_id[packed["id"]]["limitations"]
