from tests.support.publication_inputs import read_original_frame
from data_agent.tools.registry import registry
from tests.support.publication_inputs import persist_original_data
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
    ("run_python",{"code":"df=get_dataset('orders'); result={'sum':float(df['amount'].sum())}","inputs":["orders"],"outputs":[{"key":"sum","kind":"measurement"}]},"result_data"),
    ("analyze_time_series",{"name":"orders","date_col":"day","value_col":"amount"},"statistics"),
    ("top_n",{"name":"orders","sort_by":"amount","n":12},"records"),
    ("distribution_analysis",{"name":"orders","columns":"amount"},"amount"),
    ("forecast",{"name":"orders","target_col":"amount","date_col":"day","periods":3},"forecast"),
])
def test_actual_family_keeps_original_complete_measurements(engine,tool,args,key):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30),"x":range(1,31),"amount":range(1,31),"group":["A","B","C"]*10}))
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
    from tests.support.source_units import unit_request as request
    loop,_=engine
    persist_original_data(loop,"other",pd.DataFrame({"amount":[60,120]}))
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
        from tests.test_native_publication_statistics import _declared_delivery_gap
        assert _declared_delivery_gap(loop)==('failed' if fault in {'wrong_dataset','wrong_window'} else 'not_computed')
        if fault in {'wrong_dataset','wrong_window'}:
            assert all('product_scope_mismatch' in observed['gap']['reason']
                for observed in loop._publication_runtime.projection.values())
    else:assert len(row["claim_ids"])==4 and row["gap"] is None


@pytest.mark.parametrize("rate,expected",[(.051,1142.4),(.01417,317.408)])
def test_registered_python_product_uses_original_operands_and_model_cannot_replace_value(engine,rate,expected):
    from data_agent.agent.publication import runtime, turns
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response, ToolCall
    from tests.support.publication_runtime import native_terminal_draft
    from data_agent.tools.data_io import _record_trust_workflow
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"users":[22400],"rate":[rate]}))
    from tests.test_native_business_contracts import seed
    seed(loop)
    code="df=get_dataset('orders'); result={'users':int(df['users'].iloc[0]),'rate':float(df['rate'].iloc[0]),'product':float(df['users'].iloc[0]*df['rate'].iloc[0])}"
    args={"code":code+"\nresult={'calculation':result}","inputs":["orders"],"outputs":[{"key":"calculation","kind":"table"}]}
    native_operation_request(loop,'Compute product of current operands',['start_analysis','run_python'],
        proposed=[ToolCall('numeric-start','start_analysis',{'datasets':['orders']}),ToolCall('numeric-product','run_python',args)])
    started,selection=native_tool_receipt(loop,'automatic','start_analysis',{'datasets':['orders']})
    assert started and selection['status']=='started'
    from tests.support.publication_runtime import declare_review_original
    declare_review_original(loop,original='Compute product of current operands')
    rid,result=native_tool_receipt(loop,'automatic','run_python',args)
    assert rid and result['result_data_status']=='available'
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.operation_effects import resolve_operation_effect
    claim=next(c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        if c['basis_refs'][0]['result_path']==['result_data','calculation'])
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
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
    from tests.support.publication_runtime import _NativeProductModel
    for author in (loop.client,loop.auxiliary_llm_client):
        if isinstance(author,_NativeProductModel):
            author.review_execution_data.add(encode({'calculation':{'users':22400,'rate':rate,'product':22400*rate}}))
    body,error=runtime.publish(loop,native_terminal_draft(loop,product_refs=[('effect',effect['id'])]));assert error is None
    retained=next(e for e in loop._accepted_answer['source_snapshot']['effects'] if e['id']==effect['id'])
    assert retained['details']['outputs']['calculation']['product']==pytest.approx(expected,abs=1e-10)
    assert not any(t['kind']=='claim' and t['ref']==claim['id'] and t['disposition']=='accepted'
                   for t in loop._accepted_answer['render_trace'])
    from data_agent.agent.publication.answer_source import build_view
    assert not build_view(loop._accepted_answer,'turn')[0]['claims']
    assert code not in body
    shown=visible_text(body);data,_=json.JSONDecoder().raw_decode(shown[shown.index('{'):])
    assert data['calculation']['users']==22400 and data['calculation']['rate']==rate
    assert data['calculation']['product']==pytest.approx(expected,abs=1e-10)
    assert not getattr(loop,"_turn_finalization_recovery_used",False)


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
    ("synthesize_time_series",{"datasets":"orders,other","date_col":"day","metrics":"orders:amount,other:amount"},["aligned_rows","coverage"]),
])
def test_remaining_actual_families_publish_original_results_and_current_sources(engine,tool,args,keys):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.source_units import unit_request as request
    from tests.support.publication_runtime import draft
    from data_agent.session.history import load_session
    loop,_=engine
    from tests.support.publication_runtime import _NativeProductModel
    # This is a fact/source mechanism oracle, not a natural semantic test.
    # Provide its original one-review dependency explicitly for this case.
    loop.auxiliary_llm_client=_NativeProductModel('fixed fact verification',None,None,{},[], authorization_permissions='all')
    frame=pd.DataFrame({"day":list(pd.date_range("2026-09-01",periods=40))*2,"x":list(range(1,41))*2,
        "amount":[2*x+1+(i//40)*5 for i,x in enumerate(list(range(1,41))*2)],"group":["A"]*40+["B"]*40,
        "user":["u"+str(i%10) for i in range(80)],"class":[i%2 for i in range(80)],
        "treat":[0]*40+[1]*40,"period":([0]*20+[1]*20)*2,"step":(["view"]*20+["buy"]*20)*2,"count":[2]*20+[1]*20+[3]*20+[1]*20})
    persist_original_data(loop,"orders",frame)
    persist_original_data(loop,"other",frame.iloc[2:-2].copy())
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
        assert claims[0]['basis_refs'][0]['data_identities']==result['source_identities']
        assert ('source_identities',) not in paths, 'Complete source identities remain original evidence, not an extra measured value.'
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
    persist_original_data(loop,"orders",pd.DataFrame({"integer":[9_000_000_000_000_000_001],"value":[value],"missing":[None]}))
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
    from data_agent.agent.publication.contracts import digest
    expected={'first':180,'oversized_group':['detail-'+str(i)+'x'*210 for i in range(280)],
        'last_required_group':{'name':'final','amount':999}}
    reports=[c for c in request['claims'] if c['target'].get('tool')=='run_python' and c['value']==expected]
    assert len(reports)==1,request['claims']
    report=reports[0];assert report['target']['completion_gap']['status']=='evidence_insufficient'
    effects=[e for e in request['answer_context']['effects'] if e['action']=='run_python'
        and e['object']['kind']=='program_output']
    assert len(effects)==1 and effects[0]['details']['outputs']=={'report':expected}
    assert not effects[0].get('completion_gap')
    roots=[part for part in request['parts'] if part.get('request_root')]
    assert len(roots)==1
    part=roots[0];assert part['text']==original
    data=[part for part in request['parts'] if part.get('presentation_position',{}).get('readonly')]
    assert data and any(len(part['text'])>12000 for part in data)
    for segment in data:
        position=segment['presentation_position'];binding=position['source_binding']
        assert segment['text']==position['original_text'] and binding['content_sha256']==digest(segment['text'])
        if position['path'] in (['value'],['details','outputs']):
            assert json.loads(segment['text'])=={'report':expected}
    assert effects[0]['id'] in part['support_refs']
    assert (report['id'] in part['support_refs']) is professional
    source={'start':0,'end':len(original)}
    checks=([{'source':source,'kind':'result','outcome':'satisfied','support_refs':[report['id']],
        'reason':'Deliberately overclaim a professional result from complete custom output.'}] if professional else [
        {'source':source,'kind':'operation','outcome':'satisfied','support_refs':[effects[0]['id']],
         'reason':'The actual registered program-output effect proves execution only.'},
        {'source':source,'kind':'presentation','outcome':'satisfied','support_refs':[report['id']],
         'reason':'All frozen original groups and final value are retained as program output.'}])
    votes=[{'part_id':segment['part_id'],'disposition':'accept' if segment['presentation_position']['path'] in (['value'],['details','outputs']) else 'gap',
            'reason':'Accept the independently fixed complete report; input metadata is not requested.'} for segment in data]
    wire=document(request,[*votes,{'part_id':part['part_id'],'disposition':'accept',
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
        slot=next(slot for slot,row in decision_slots(request).items() if row['part_id']==part['part_id'])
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


def test_original_large_program_output_capacity_failure_keeps_full_original_without_raw_fallback(engine,tmp_path):
    from copy import copy
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.live_review import review_view,INSTRUCTIONS
    from data_agent.llm.request_policy import resolve_request_budget,RequestCapacityError
    from data_agent.config import get_config
    loop,original,root,rid,result,host,claim,effect=_oversized_program_output_case(engine,tmp_path)
    cfg=get_config();tiny=copy(cfg);tiny.model_max_input_tokens=1
    requests=[]
    def unavailable(request):
        view=review_view(request)
        data=[part for part in view['parts'].values() if part.get('presentation_position',{}).get('readonly')]
        assert any(len(part['text'])>12000 and 'last_required_group' in part['text'] and '999' in part['text'] for part in data)
        requests.append(view)
        # The actual complete encoded audit is admitted by the existing
        # request budget. This deliberately tiny policy refuses it unchanged.
        try:
            resolve_request_budget(cfg.model_id,tiny,cfg.max_tokens).admit([
                {'role':'system','content':INSTRUCTIONS},{'role':'user','content':encode(view)}])
        except RequestCapacityError as exc:
            assert exc.code=='request_context_capacity'
            raise
        raise AssertionError('The fixture must reach the original capacity refusal')
    answer=compose_component(PublicationService(host,auditor=unavailable),
        selected={('effect',effect['id']):[root['id']]}).as_dict()
    assert len(requests)==1 and answer['audit_status']!='reviewed'
    assert next(row for row in answer['source_snapshot']['effects'] if row['id']==effect['id'])['details']['outputs']=={'report':result['result_data']['report']}
    assert len(result['result_data']['report']['oversized_group'])==280
    assert result['result_data']['report']['last_required_group']=={'name':'final','amount':999}
    assert 'detail-279' not in answer['body'] and 'Python程序输出：' not in answer['body']
    assert all(row['status']!='answered' for row in answer['requirement_outcomes'])
    assert not any(row.get('purpose')=='product_presentation' and row['disposition']=='accepted' for row in answer['render_trace'])
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='run_python'])==1


def test_model_metadata_overflow_preserves_host_facts_and_marks_open_work_unassessed(engine):
    from data_agent.llm.request_policy import RequestCapacityError, resolve_request_budget
    from copy import copy
    from data_agent.agent.publication.service import PublicationService
    from tests.support.source_units import unit_request as request
    from tests.support.publication_runtime import draft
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
    from tests.support.publication_inputs import load_original_input
    from data_agent.agent.publication.native import resolve_native_products
    from tests.support.source_units import unit_request as request
    loop,cfg=engine
    source=tmp_path/'original.csv'
    source.write_bytes(b'amount\n10\n20\n')
    input_receipt,loaded=load_original_input(loop,source,'uploaded')
    assert input_receipt and loaded['status']=='loaded',loaded
    original=loop.context.workspace._publication_data_identity('uploaded')
    native_operation_request(loop,'将 uploaded 原表无改值导出为本会话 copy.csv。',['export_data'])
    export_receipt,exported=native_tool_receipt(loop,'registry','export_data',{'name':'uploaded','path':'output/copy.csv'})
    assert export_receipt and 'error' not in exported,exported
    from data_agent.session.artifact_paths import resolve_reference
    copy_path=resolve_reference('output/copy.csv',project=cfg.project_resolved,sessions=cfg.sessions_resolved,session_id=loop.session_id)
    copy_receipt,loaded=load_original_input(loop,copy_path,'copy')
    assert copy_receipt and loaded['status']=='loaded',loaded
    copied=loop.context.workspace._publication_data_identity('copy')
    assert original['fingerprint']==copied['fingerprint']
    assert original['version_id']!=copied['version_id']
    assert copied['source_origins'][0]['kind']=='session_generated'
    assert original['version_id'] not in copied['ancestor_version_ids']
    assert '探索' in loaded['message']
    original_goal=request(loop,'合计原上传金额',{'kind':'measurement','scope':{
        'datasets':['uploaded'],'metrics':['amount'],'quantity':'sum'}})
    goal=deepcopy(original_goal)
    # A genuine independent calculation of the generated file still cannot
    # satisfy the exact original uploaded-source obligation.
    request(loop,'单独核对会话生成 copy 的 amount 合计，不采用为原上传证明。',{
        'kind':'measurement','scope':{'datasets':['copy'],'metrics':['amount'],'quantity':'sum'}})
    rid,_=execute(loop,'describe_dataset',{'name':'copy','record_count':False,'sum_columns':['amount']})
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    total=next(c for c in claims if c.get('target',{}).get('statistic')=='sum')
    assert total['value']==30 and any('会话生成文件' in limit for limit in total['limitations'])
    from data_agent.agent.publication.deliveries import catalogue,matches
    row=next(r for r in catalogue(claims) if r['id']==total['id'])
    assert not matches(goal['request_obligations'][0]['delivery'],row,goal['source_data_identities'],explicit=True)
    assert total['basis_refs'][0]['data_identities']['copy']['source_origins']==copied['source_origins']
    assert original_goal==goal
    from data_agent.session.workspace_metadata import workspace_metadata_datasets
    metadata=workspace_metadata_datasets(json.loads((cfg.sessions_resolved/loop.session_id/'workspace_meta.json').read_bytes()))
    assert metadata['copy']['data_identity']==copied


@pytest.mark.parametrize("product",["mean","forecast"])
def test_s1_actual_prebound_business_product_reaches_visible_answer(engine,product):
    from tests.test_trusted_publication_runtime import draft
    loop,_=engine
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[], authorization_permissions='all')
    persist_original_data(loop,"orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30),"amount":range(1,31)}))
    scope={"datasets":["orders"],"metrics":["amount"]}
    scope.update({"quantity":"mean"} if product=="mean" else {"parameters":{"forecast_periods":3}})
    declared=_s1_register(loop,"交付amount均值" if product=="mean" else "交付amount未来三期预测",[{"kind":"measurement" if product=="mean" else "forecast","scope":scope}])
    rid,result=execute(loop,"distribution_analysis" if product=="mean" else "forecast",{"name":"orders","columns":"amount"} if product=="mean" else {"name":"orders","target_col":"amount","date_col":"day","periods":3})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    from data_agent.agent.publication.facts import load_execution_binding
    dispatch=load_execution_binding(loop.context,receipt)
    assert dispatch['method']==receipt['tool_name'] and dispatch['method_parameters']==registry.get(dispatch['method']).effective_arguments(receipt['arguments'])
    assert declared['requirement_ids'][0] in receipt['requirement_ids']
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


def test_actual_calculation_does_not_close_the_original_open_explanation(engine):
    from tests.support.publication_runtime import _NativeProductModel,native_tool_receipt,draft
    loop,_=engine
    original='记录数、解释与amount均值'
    explanation={'kind':'interpretation','scope':{'datasets':['orders']}}
    _s1_register(loop,original,[
        {'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},
        {'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}}])
    from tests.support.plan_inputs import declare_goal_deliveries
    declare_goal_deliveries(loop,[(loop.context.turn_requirement_ids[0],explanation['kind'],explanation['scope'])])
    reviewer=_NativeProductModel('',None,None,None,[explanation],review_original=original,expected_result_available=False,
        review_proposals=[{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},
            {'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}}], authorization_permissions='all')
    loop.auxiliary_llm_client=reviewer
    _,count=execute(loop,'describe_dataset',{'name':'orders'})
    assert count['shape']['rows']==12
    _,statistics=execute(loop,'distribution_analysis',{'name':'orders','columns':'amount'})
    assert statistics['amount']['mean']==15
    snapshot=component_snapshot(loop)
    origins=snapshot.as_dict()['requirements'][0]['obligation_origins']
    assert any(o.get('proposed_delivery',{}).get('kind')=='interpretation' for o in origins)
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections',[]))
    assert error is None and loop._accepted_answer['requirement_outcomes'][0]['status']=='partial'
    assert len(reviewer.audit_requests)==1
    assert any(p['kind']=='request' and p['text']==original for p in reviewer.audit_requests[0]['parts'].values())
    assert not hasattr(loop.context.analysis_state,'analysis_plan')


@pytest.mark.parametrize("fault",["parameter","internal_contract","post_dispatch"])
def test_s1_gap_distinguishes_wrong_product_contract_and_absent_prebinding(engine,monkeypatch,fault):
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=30),"amount":range(1,31)}))
    spec={"kind":"forecast","scope":{"datasets":["orders"],"metrics":["amount"],"parameters":{"forecast_periods":3}}}
    _s1_register(loop,"交付未来三期amount",[spec])
    if fault=="post_dispatch":
        args={"name":"orders","date_col":"day","target_col":"amount","periods":3}
        from tests.support.execution_authorization import authorize_existing_request
        from data_agent.llm.client import ToolCall
        authorize_existing_request(loop,permitted=('describe_dataset','forecast'),source_refs=['orders'],
            proposed=[ToolCall('original_forecast_scope','forecast',args)])
        _, observed=execute(loop,'describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})
        assert observed['shape']['rows']==30
        before=deepcopy(loop.context.analysis_state.tool_receipts)
        with pytest.raises(ContractError) as rejected:registry.execute("forecast",args)
        assert rejected.value.code=='request_frame'
        assert loop.context.analysis_state.tool_receipts==before
        from tests.test_native_publication_statistics import _declared_delivery_gap
        assert _declared_delivery_gap(loop)=='not_computed'
        rid,result=execute(loop,'forecast',args)
        assert [row['yhat'] for row in result['forecast']]==[31.,32.,33.]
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
    elif fault=='post_dispatch':
        from data_agent.agent.publication import native
        original_adapter=native._native_products
        def missing_sequence(context,receipt,payload,binding,**kwargs):
            claims,gaps=original_adapter(context,receipt,payload,binding,**kwargs)
            if receipt['id']==rid:
                actual=[claim for claim in claims if claim['target'].get('business_product',{}).get('kind')=='forecast']
                assert actual and actual[0]['value']==result['forecast']
                native_calls.append({'session_id':context.session_id,'receipt_id':receipt['id']})
                claims=[claim for claim in claims if claim not in actual]
            return claims,gaps
        monkeypatch.setattr(native,'_native_products',missing_sequence)
    projection={}
    req=component_snapshot(loop,observed_projection=projection).as_dict()["requirements"][0]
    delivery,=[row for row in projection.values() if row['kind']=='forecast']
    if fault=="internal_contract":
        assert native_calls and all(c['session_id']==loop.session_id and c['receipt_id']==rid for c in native_calls)
    if fault=="post_dispatch":
        from tests.test_native_publication_statistics import _declared_delivery_gap
        assert native_calls and all(call['receipt_id']==rid for call in native_calls)
        assert delivery['gap']['status']=='evidence_insufficient' and not req['claim_ids']
        assert '没有实际预测序列' in delivery['gap']['reason']
        assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='forecast'])==1
    else:
        from tests.test_native_publication_statistics import _declared_delivery_gap
        assert delivery['gap']['status']=='failed',delivery
        assert ("product_scope_mismatch" if fault=="parameter" else "result_contract_mismatch") in delivery['gap']['reason']
        assert "没有实际预测序列" not in delivery['gap']['reason']


def test_large_requested_table_expands_past_64k_tokens_and_hard_limit_never_truncates_rows(engine,monkeypatch):
    from data_agent.agent.publication.runtime import model_publication_context
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.llm.request_policy import count_request_tokens, RequestCapacityError, ONE_SHOT
    from data_agent.llm.client import LLMClient
    from types import SimpleNamespace as NS
    from data_agent.agent.publication.contracts import encode
    loop,cfg=engine
    frame=pd.DataFrame({"amount":range(3000),"label":["字段"*30+str(i) for i in range(3000)]})
    persist_original_data(loop,"orders",frame)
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
    from tests.support.source_units import unit_request as request
    from data_agent.agent.publication.runtime import model_publication_context
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.deliveries import project_deliveries
    loop,_=engine
    request(loop,"报告当前合计并解释",{"kind":"measurement","scope":{"datasets":["orders"],"metrics":["amount"],"quantity":"sum"}})
    execute(loop,"describe_dataset",{"name":"orders"})
    claims=collect_products(loop.context.analysis_state,loop.session_id)[0]
    state=loop.context.analysis_state
    rows,projection=project_deliveries(state.answer_requirements,claims)
    binding={'claim_ids':list(dict.fromkeys(cid for origin in state.answer_requirements[0]['request_obligations']
        for delivery in [origin['delivery']]
        for cid in projection[delivery['id']]['claim_ids'])),'context_claim_ids':[c['id'] for c in claims],
        'open_purposes':['interpretation']}
    # This is a pure packing component, separate from the canonical runtime
    # snapshot: all facts still come from actual native receipts.
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    actual=component_snapshot(loop).as_dict()
    requirement=deepcopy(actual['requirements'][0]);requirement.update(binding)
    snapshot=freeze_host_snapshot(session_id=loop.session_id,turn_id=actual['turn_id'],
        history_revision=actual['history_revision'],requirement_revision=actual['requirement_revision'],mode='analysis',
        requirements=[requirement],claims=actual['claims'],artifacts=actual['artifacts'],effects=actual['effects'],
        data_identities=actual['data_identities'],uses_result_context=True)
    host=snapshot.as_dict()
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


from tests.support.component_drafts import model_product_slots
from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import AppClient, declare_review_original
from tests.support.publication_runtime import native_tool_receipt
from tests.support.rendered_text import table_rows,visible_text
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('cold',[False,True])
@pytest.mark.parametrize('filtered',[False,True])
def test_actual_ratio_method_metadata_survives_derive_and_cold_correction(core_engine,cold,filtered):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import ToolCall
    from data_agent.session.history import load_session
    from tests.support.publication_inputs import persist_original_data
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg=core_engine
    persist_original_data(loop,'ratio_source',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),
        'cost':[10,20,30,40],'orders':[2,4,5,8]}))
    output='ratio_filtered' if filtered else 'ratio_source_per_order'
    args={'name':'ratio_source','field_name':'per_order','expression':'cost / orders'}
    native_operation_request(loop,('派生每单成本，筛选cost大于等于20，再按两期分子合计除以分母合计比较。' if filtered else '派生每单成本，并按两期分子合计除以分母合计比较。'),['derive_field','compare_periods'])
    initial=authorize_existing_request(loop,permitted='all',proposed=[ToolCall('derive_ratio','derive_field',args)])
    rid,result=native_tool_receipt(loop,'automatic','derive_field',args)
    assert rid and result['dataset']=='ratio_source_per_order'
    if filtered:
        transformed,subset=native_tool_receipt(loop,'automatic','transform_data',{'name':'ratio_source_per_order',
            'operation':'filter','condition':'cost >= 20','save_as':output})
        assert transformed and subset['rows']==3
    loop._auto_save()
    meta=json.loads((cfg.sessions_resolved/loop.session_id/'workspace_meta.json').read_bytes())
    assert meta['datasets'][output]['column_algebra']['per_order']=={
        'operator':'non_additive','numerator':'cost','denominator':'orders'}
    def compare(target):
        args={'name':output,'date_col':'day','metrics':'per_order',
            'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}
        _,refused=native_tool_receipt(target,'automatic','compare_periods',args)
        assert refused['error_type']=='non_additive_metric_requires_formula'
        rid,result=native_tool_receipt(target,'automatic','compare_periods',dict(args,metric_formulas={
            'per_order':{'operator':'ratio_of_sums','numerator':'cost','denominator':'orders'}}))
        assert rid and result['metrics']['per_order']['exact_aggregates']['period_a']==5
        assert result['metrics']['per_order']['exact_aggregates']['period_b']==pytest.approx(70/13)
        assert not any(r['tool_name']=='start_analysis' for r in target.context.analysis_state.tool_receipts)
    if cold:
        def reload():
            restored=AgentLoop(client=object(),session_id=loop.session_id)
            restored.messages=load_session(loop.session_id)['messages']
            restored._restore_workspace()
            with use_agent_context(restored.context):
                native_operation_request(restored,'比较当前每单成本的两期窗口，保留原比率公式。',['compare_periods'])
                author=authorize_existing_request(restored,permitted='all',proposed=[ToolCall('read_ratio','compare_periods',{
                    'name':output,'metrics':'per_order','date_col':'day',
                    'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'})])
                compare(restored)
                assert len(author.requests)==1
        Context().run(reload)
    else:
        compare(loop)
    assert len(initial.requests)==1


@pytest.mark.parametrize('date_fields', [[], ['day'], ['day', 'PRIVATE_DATE_Alice']])
def test_selected_total_qualifies_each_saved_date_observation_separately(core_engine, date_fields):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop, cfg = core_engine
    frame = pd.DataFrame({'day': pd.to_datetime(['2020-07-01', '2020-07-03']), 'PRIVATE_DATE_Alice': pd.to_datetime(['2030-01-01', '2030-01-09']), 'amount': [10, 20]})
    persist_original_data(loop, 'orders', frame)
    original = 'Report the actual amount total and only permitted typed date observations. Observation coverage is not a collection cutoff or a requested execution window.'
    root = native_operation_request(loop, original, ['describe_dataset'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope()
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount', *date_fields], 'row_scope': None, 'granularities': ['aggregate']}]
    args = {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}
    author = authorize_existing_request(loop, permitted=['describe_dataset'], business_scope=permission, proposed=[ToolCall('describe_original', 'describe_dataset', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'describe_dataset', args)
    assert rid and result['field_statistics'][0]['stats']['sum'] == 30
    assert result['observation_window']['columns']['day']['distinct_values'] == 2
    runtime.publication_prompt(loop)
    offered = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = offered
    view = json.loads(offered.view_json)
    selected, = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['target'].get('metric') == 'amount' and (row['target'].get('statistic') == 'sum')]
    claim = next((row for row in loop._publication_runtime.snapshot.as_dict()['claims'] if row['id'] == model_product_slots(view)[selected]['ref']))
    assert set(claim['target']['observed_date_columns']['columns']) == {'day', 'PRIVATE_DATE_Alice'}
    poisoned = deepcopy(claim)
    poisoned['scope'].update(population='PRIVATE_SCOPE_Alice', grain='PRIVATE_GRAIN_Alice', time_scope=encode({'parameters': {'condition': 'PRIVATE_PARAMETER_Alice'}, 'other': 'PRIVATE_OTHER_Alice'}))
    renderer = Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim', poisoned, context=[poisoned], part_id='isolated_scope', requirement_ids=[root['id']])
    isolated = renderer.body
    assert all((value not in isolated for value in ('PRIVATE_SCOPE_Alice', 'PRIVATE_GRAIN_Alice', 'PRIVATE_PARAMETER_Alice', 'PRIVATE_OTHER_Alice')))
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('publish_total', 'submit_answer', {'products': [selected], 'content': []})])
    response.request_frame = offered
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and has_numeric_literal(body, 30) and ('采集截止：未知' in body)
    for column, stamp in [('day', '2020-07-01'), ('PRIVATE_DATE_Alice', '2030-01-01')]:
        assert (stamp in body) == (column in date_fields)
    assert ('PRIVATE_DATE_Alice' in visible_text(body)) == ('PRIVATE_DATE_Alice' in date_fields)
    assert ('未获本轮披露资格' in body) == (len(date_fields) < 2)
    assert len(author.requests) == 1 and len(reviewer.audit_requests) <= 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    answer = read_answer(loop.session_id, reference)
    from data_agent.agent.publication.answer_source import accepted_product_detail_paths
    expected_paths = [['target', 'observed_date_columns', 'columns', column] for column in date_fields]
    assert sorted(accepted_product_detail_paths(answer, 'claim', claim['id'])) == sorted(expected_paths)
    public, _ = build_view(answer, 'turn')
    assert ('PRIVATE_DATE_Alice' in visible_text(public['body'])) == ('PRIVATE_DATE_Alice' in date_fields)
    if 'PRIVATE_DATE_Alice' not in date_fields:
        assert 'PRIVATE_DATE_Alice' not in encode(public)
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    shown_messages = public_messages(saved['messages'], loop.session_id)
    shown_reply = next((row for row in shown_messages if row.get('answer_ref') == reference))
    assert ('PRIVATE_DATE_Alice' in visible_text(shown_reply['content'])) == ('PRIVATE_DATE_Alice' in date_fields)
    if 'PRIVATE_DATE_Alice' not in date_fields:
        assert 'PRIVATE_DATE_Alice' not in encode(shown_messages)
    content = answer['body']
    assert has_numeric_literal(content,30,html=False) and ('PRIVATE_DATE_Alice' in visible_text(content))==('PRIVATE_DATE_Alice' in date_fields)
    if 'PRIVATE_DATE_Alice' not in date_fields:
        assert 'PRIVATE_DATE_Alice' not in content
    assert path.read_bytes() == raw and digest(raw.decode('utf-8')) == reference['sha256']
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.test_n2_multiturn_context import fixed_client
    from tests.support.review_observation import observed_turn
    receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    rewrite = NativeRewriteModel()
    sdk = []
    declare_review_original(rewrite, original=original, proposals=[declaration])
    loop.client = fixed_client(rewrite, sdk)
    loop.auxiliary_llm_client = fixed_client(rewrite, sdk)
    result = observed_turn(loop, '保留原口径与已发表结果，改写为简述，不新增计算或日期详情。')
    newer_ref = loop.context.analysis_state.accepted_answers[-1]
    newer = read_answer(loop.session_id, newer_ref)
    assert newer_ref != reference and all((row['status'] == 'answered' for row in newer['requirement_outcomes'])), result
    assert has_numeric_literal(newer['body'], 30)
    for column, stamp in [('day', '2020-07-01'), ('PRIVATE_DATE_Alice', '2030-01-01')]:
        assert (stamp in newer['body']) == (column in date_fields)
    assert sorted(accepted_product_detail_paths(newer, 'claim', claim['id'])) == sorted(expected_paths)
    assert [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'describe_dataset'] == [row for row in receipts if row['tool_name'] == 'describe_dataset']
    assert path.read_bytes() == raw


@pytest.mark.parametrize('date_fields',[[],['day'],['day','PRIVATE_DATE_Alice']])
def test_describe_actual_method_members_follow_the_shared_scalar_body_component(core_engine,date_fields):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    from data_agent.agent.execution_authorization import receipt_output_scope
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.rendered_text import has_numeric_literal
    loop,_=core_engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[10,20],
        'day':pd.to_datetime(['2020-07-01','2020-07-03']),
        'PRIVATE_DATE_Alice':pd.to_datetime(['2030-01-01','2030-01-09'])}))
    root=native_operation_request(loop,'Compute the original row count and amount total, with permitted typed date observations.',['describe_dataset'])
    permission=scope();permission['output_limits']=[{'source_ref':'orders','fields':['amount',*date_fields],
        'row_scope':None,'granularities':['aggregate','metadata']}]
    arguments={'name':'orders','record_count':True,'sum_columns':['amount']}
    author=authorize_existing_request(loop,permitted=['describe_dataset'],business_scope=permission,
        proposed=[ToolCall('two_real_scalars','describe_dataset',arguments)])
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',arguments)
    assert rid and result['shape']['rows']==2 and result['field_statistics'][0]['stats']['sum']==30
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    products=[next(row for row in claims if row['target'].get('statistic')==statistic) for statistic in ('rows','sum')]
    paths=product_detail_paths(receipt_output_scope(loop.context,receipt),products,[])
    renderer=Renderer(product_detail_paths=paths);renderer.bind_products(products)
    for product in products:renderer.add_claim(product,part_id=product['id'],ref=product['id'],requirement_ids=[root['id']])
    body=renderer.body
    assert has_numeric_literal(body,2) and has_numeric_literal(body,30)
    actual=[row for row in renderer.trace if row['kind']=='claim']
    assert len(actual)==2 and len({(row['start'],row['end']) for row in actual})==1
    expected=[['target','observed_date_columns','columns',name] for name in date_fields]
    for product in products:assert sorted(renderer.displayed_detail_paths(product))==sorted(expected)
    for name,stamp in [('day','2020-07-01'),('PRIVATE_DATE_Alice','2030-01-01')]:assert (stamp in body)==(name in date_fields)
    assert len(author.requests)==1


@pytest.mark.parametrize('consumer',['forecast','synthesize_time_series','run_python','create_chart'])
@pytest.mark.parametrize('operation',['filter','rename','resample'])
@pytest.mark.parametrize('gap',[False,True])
def test_native_derived_publication_readers_keep_parent_instants_and_future_coordinates(core_engine,monkeypatch,consumer,operation,gap):
    import json
    import numpy as np
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.products import read_products,collect_products
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.turns import RequestFrame
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    loop,_=core_engine
    dates=pd.date_range('2026-09-01T09:00:00',periods=30)
    parent=pd.DataFrame({'when':[pd.Timestamp('2026-08-01T09:00:00'),*dates],'amount':[999,*range(1,31)]},index=[0]*31)
    persist_original_data(loop,'parent',parent)
    if consumer=='synthesize_time_series':
        persist_original_data(loop,'other',pd.DataFrame({'when':dates,'orders':range(101,131)}))
    first={'name':'parent','operation':'filter','condition':"when >= '2026-09-01'",'save_as':'child' if operation=='filter' else 'selected'}
    second=({'name':'selected','operation':'rename','rename_mapping':{'when':'child_clock'},'save_as':'child'} if operation=='rename' else
        {'name':'selected','operation':'resample','date_col':'when','freq':'D','resample_agg':{'amount':'sum'},'save_as':'child'})
    column='child_clock' if operation=='rename' else 'when'
    args=({'name':'child','date_col':column,'target_col':'amount','periods':3,'method':'auto'} if consumer=='forecast' else
        {'datasets':'child,other','date_col':column,'metrics':'child:amount,other:orders'} if consumer=='synthesize_time_series' else
        {'inputs':['child'],'code':"df=get_dataset('child'); result={'total':int(df['amount'].sum())}",'outputs':[{'key':'total','kind':'measurement'}],'purpose':'original raw output'} if consumer=='run_python' else
        {'data':'child','chart_type':'line','x_col':column,'y_col':'amount','purpose':'exploratory','title':'Native child original values'})
    if consumer=='synthesize_time_series' and operation=='rename':
        # Both explicitly selected inputs use the same actual date-role name;
        # each still resolves to its own original source identity and clock.
        other={'name':'other','operation':'rename','rename_mapping':{'when':'child_clock'},'save_as':'other_child'}
        args['datasets']='child,other_child';args['metrics']='child:amount,other_child:orders'
    original='Use the native child and deliver only permitted actual members. Keep original parent instants distinct from child day labels and future forecast coordinates.'
    root=native_operation_request(loop,original,['transform_data',consumer])
    names=('parent','other') if consumer=='synthesize_time_series' else ('parent',)
    permission=scope(datasets=names,operations=('transformation','modeling','python','chart'))
    for source in permission['sources']:source['allow_derived']=True
    window=({'period_a':'2026-09-01T09:00:00~2026-09-14T09:00:00','period_b':'2026-09-16T09:00:00~2026-10-03T23:59:59','filters':{'date_column':'when'}} if gap else
        {'start_date':'2026-09-01T09:00:00','end_date':'2026-10-03T23:59:59','filters':{'date_column':'when'}})
    permission['output_limits']=[{'source_ref':'parent','fields':None,'row_scope':window,'granularities':['records','aggregate','metadata']}]
    author=authorize_existing_request(loop,permitted=['transform_data',consumer],business_scope=permission,
        proposed=[ToolCall('actual_filter','transform_data',first)])
    first_id,filtered=native_tool_receipt(loop,'registry','transform_data',first);assert first_id and filtered['rows']==30
    if operation!='filter':assert native_tool_receipt(loop,'registry','transform_data',second)[0]
    if consumer=='synthesize_time_series' and operation=='rename':assert native_tool_receipt(loop,'registry','transform_data',other)[0]
    declaration=({'kind':'forecast','scope':{'datasets':['child'],'metrics':['amount'],'parameters':{'forecast_periods':3,'forecast_date_col':column,'forecast_method':'auto','forecast_output':'forecast'}}} if consumer=='forecast' else
        {'kind':'series','scope':{'datasets':args['datasets'].split(','),'metrics':['amount','orders'],'parameters':{'synthesis_date_col':column,'synthesis_metrics':dict(part.split(':') for part in args['metrics'].split(',')),'synthesis_output':'aligned_data'}}} if consumer=='synthesize_time_series' else
        {'kind':'chart','scope':{'datasets':['child'],'metrics':['amount'],'parameters':{'chart_type':'line'}}} if consumer=='create_chart' else
        _operation_spec(consumer,args,['child']))
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    fits=[];fit=np.polyfit
    def observed_fit(*values,**kwargs):fits.append(1);return fit(*values,**kwargs)
    monkeypatch.setattr(np,'polyfit',observed_fit)
    if consumer=='create_chart':
        from plotly.graph_objects import Figure
        def unavailable(self,**kwargs):raise RuntimeError('Fixed renderer unavailable; interactive original arrays retained.')
        monkeypatch.setattr(Figure,'to_image',unavailable)
    rid,result=native_tool_receipt(loop,'registry',consumer,args,result_kind='tool' if consumer=='create_chart' else 'data')
    assert rid and len(author.requests)==1
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    current=receipt_output_scope(loop.context,receipt)
    if consumer=='create_chart':
        assert not result.is_error
        _,graphs,_,_,_,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
        graph,=graphs
        assert (graph['id'] not in disclosure_exclusions(*current,rows,[],graphs,[]))==(not gap)
    else:
        if consumer=='forecast':
            assert [row['yhat'] for row in result['forecast']]==[31.,32.,33.] and len(fits)==2
            assert result['backtest_split']['training_points']==27 and result['backtest_split']['validation_points']==3
        elif consumer=='synthesize_time_series':assert len(result['aligned_data'])==30 and result['aligned_data'][14]['child']==15
        else:assert result['result_data']=={'total':465} and result['input_views']['child']['rows']==30
        runtime.publication_prompt(loop)
        frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
        offered={row['ref'] for row in model_product_slots(json.loads(frame.view_json)).values()}
        if consumer=='run_python':
            effect,=[row for row in loop._publication_runtime.snapshot.as_dict()['effects'] if row['receipt_id']==rid]
            assert (effect['id'] in offered)==(not gap)
        else:
            claims,_=read_products(loop.context.analysis_state,receipt)
            by_path={tuple(row['basis_refs'][0]['result_path']):row for row in claims}
            path=('date_range',) if consumer=='forecast' else ('aligned_data',)
            assert (by_path[path]['id'] in offered)==(not gap)
            if consumer=='forecast':assert by_path[('forecast',)]['id'] in offered and len(fits)==2
    assert len(fits)==(2 if consumer=='forecast' else 0)
