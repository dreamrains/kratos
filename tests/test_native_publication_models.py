from tests.support.publication_runtime import native_method_call, native_method_result
from tests.support.publication_inputs import persist_original_data,read_original_frame
from tests.support.source_units import external_source_write
"""Native model training, explanations, feature engineering, optimization, and sensitivity."""
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer

import json

import pandas as pd
import pytest

from tests.support.native_method_cases import _ml_frame
from tests.support.native_publication_cases import _s1_register, _save_native_case_observation, declared_product_ids
from tests.test_trusted_publication_semantics import engine, execute


@pytest.fixture
def original_rejections(monkeypatch):
    """Observe the real immutable-result boundary, without replacing a verdict."""
    from data_agent.tools import result_reference
    from data_agent.agent.publication.contracts import ContractError
    actual=result_reference.verify_result_identity
    rows=[]
    def observe(receipt,reference,digest):
        try:return actual(receipt,reference,digest)
        except ContractError as error:
            rows.append({'receipt_id':receipt['id'],'reference':reference,
                         'result_sha256':digest,'code':error.code,'reason':str(error)})
            raise
    monkeypatch.setattr(result_reference,'verify_result_identity',observe)
    return rows



@pytest.mark.parametrize("fault",["missing_model","stale_model"])
def test_actual_shap_keeps_model_prerequisite_and_current_identity(engine,monkeypatch,fault):
    from data_agent.tools import ml
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request,business_scope
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    shap_args={'name':'orders','target_col':'amount'}
    domain=registry.get('shap_analysis').execution_domain
    scope=business_scope(datasets=('orders',),operations=(domain,))
    scope['method_limits']=[{'operation':domain,'methods':['shap_analysis']}]
    from copy import deepcopy
    monkeypatch.setattr(ml,'_trained_models',{})
    monkeypatch.setattr(ml,'_trained_model_metadata',{})
    loop,_=engine
    frame=pd.DataFrame({'x':range(40),'amount':[x*x+1 for x in range(40)]})
    persist_original_data(loop,'orders',frame)
    if fault=='stale_model':
        execute(loop,'regression_analysis',{'name':'orders','target_col':'amount','features':'x','method':'gbrt'})
        external_source_write(loop,'orders',frame.assign(amount=frame.amount+1))
        # The hot original correctly refuses a changed durable version. Use
        # the actual cold owner to admit the new version, then reach the stale
        # estimator guard itself rather than signing an earlier source refusal.
        from contextvars import Context
        original_loop=loop
        def cold_probe():
            cold=AgentLoop(client=object(),session_id=original_loop.session_id)
            cold.context.analysis_state=load_analysis_state(original_loop.session_id)
            cold.messages=deepcopy(original_loop.messages);cold._restore_workspace()
            with use_agent_context(cold.context):
                native_operation_request(cold,'以当前orders版本核缓存模型，旧训练不能冒用当前来源。',['shap_analysis'])
                authorize_existing_request(cold,permitted=('shap_analysis',),business_scope=scope,
                    proposed=[ToolCall('current_shap_probe','shap_analysis',shap_args)])
                receipt,payload=native_tool_receipt(cold,'registry','shap_analysis',{'name':'orders','target_col':'amount'})
            return cold,receipt,payload
        loop,denied,payload=Context().run(cold_probe)
    else:
        with use_agent_context(loop.context):
            native_operation_request(loop,'以当前orders版本核缓存模型，旧训练不能冒用当前来源。',['shap_analysis'])
            authorize_existing_request(loop,permitted=('shap_analysis',),business_scope=scope,
                proposed=[ToolCall('current_shap_probe','shap_analysis',shap_args)])
            denied,payload=native_tool_receipt(loop,'registry','shap_analysis',{'name':'orders','target_col':'amount'})
    assert not denied and 'error' in payload and not payload.get('shap_importance')
    assert payload['error_type']==('stale_model_data_identity' if fault=='stale_model' else 'missing_current_model'),payload
    assert not any(r['tool_name']=='shap_analysis' for r in loop.context.analysis_state.tool_receipts)


@pytest.mark.parametrize("method",["auto","logistic","rf"])
@pytest.mark.parametrize("folds",[0,3])
def test_ml_classification_all_methods_preserve_original_label_mapping_and_confusion_oracle(engine,method,folds):
    from data_agent.tools.ml import classification
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(True))
    result=json.loads(native_method_call(loop, 'classification', "orders","target","x,z",method,folds))
    assert result["method"]=={"auto":"GradientBoostingClassifier","logistic":"LogisticRegression","rf":"RandomForestClassifier"}[method]
    assert result["requested_method"]==method and result["target_col"]=="target" and result["feature_cols"]==["x","z"]
    assert result["label_mapping"]==[{"encoded":0,"label":2},{"encoded":1,"label":3}] and result["positive_class"]==3
    truth=result["evaluation"]["y_true"];pred=result["evaluation"]["y_pred"]
    counts=[[sum(t==i and p==j for t,p in zip(truth,pred)) for j in range(2)] for i in range(2)]
    assert result["confusion_matrix"]==counts
    assert result["metrics"]["accuracy"]==round(sum(t==p for t,p in zip(truth,pred))/len(truth),4)
    fs=[]
    for i,row in enumerate(result["class_metrics"]):
        tp=counts[i][i];fp=sum(counts[j][i] for j in range(2) if j!=i);fn=sum(counts[i][j] for j in range(2) if j!=i)
        precision=tp/(tp+fp) if tp+fp else 0;recall=tp/(tp+fn) if tp+fn else 0;f=2*precision*recall/(precision+recall) if precision+recall else 0
        assert row["label"]==i+2 and row["support"]==sum(counts[i]) and row["precision"]==round(precision,4) and row["recall"]==round(recall,4) and row["f1"]==round(f,4)
        fs.append(f)
    assert result["metrics"]["f1_macro"]==round(sum(fs)/2,4)
    assert result["train_size"]==32 and result["test_size"]==8
    assert result["validation"]["scheme"]=="random_holdout" and result["validation"]["stratified"] is False
    if folds:assert result["cv"]["folds"]==folds and len(result["cv"]["scores"])==folds
    else:assert "cv" not in result


@pytest.mark.parametrize("method",["auto","linear","rf","gbrt"])
@pytest.mark.parametrize("folds",[0,3])
def test_ml_regression_all_methods_match_independent_holdout_metric_oracle(engine,method,folds):
    import math
    from data_agent.tools.ml import regression_analysis
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame())
    result=json.loads(native_method_call(loop, 'regression_analysis', "orders","target","x,z",method,folds))
    assert result["method"]=={"auto":"GradientBoostingRegressor","gbrt":"GradientBoostingRegressor","rf":"RandomForestRegressor","linear":"ElasticNet"}[method]
    truth=result["evaluation"]["y_true"];pred=result["evaluation"]["y_pred"];n=len(truth)
    mean=sum(truth)/n;sse=sum((a-b)**2 for a,b in zip(truth,pred));sst=sum((a-mean)**2 for a in truth)
    assert result["metrics"]=={"r2":round(1-sse/sst,4),"rmse":round(math.sqrt(sse/n),4),"mae":round(sum(abs(a-b) for a,b in zip(truth,pred))/n,4)}
    assert result["requested_method"]==method and result["target_col"]=="target"
    if folds:assert result["cv"]["folds"]==folds and len(result["cv"]["scores"])==folds
    else:assert "cv" not in result


@pytest.mark.parametrize("tool",["classification","regression_analysis"])
@pytest.mark.parametrize("fault",["unknown_method","target_leakage","bad_feature","missing_feature","fold_one","fold_negative","fold_too_large"])
def test_ml_invalid_declared_inputs_fail_before_recording_a_model(engine,monkeypatch,tool,fault):
    from data_agent.tools import ml
    loop,_=engine;frame=_ml_frame(tool=="classification");args={"name":"orders","target_col":"target","features":"x,z","method":"auto","cv_folds":0}
    if fault=="unknown_method":args["method"]="typo"
    if fault=="target_leakage":args["features"]="x,target"
    if fault=="missing_feature":args["features"]="absent"
    if fault=="bad_feature":frame["x"]=frame["x"].astype(object);frame.loc[0,"x"]="bad"
    if fault.startswith("fold_"):args["cv_folds"]={"fold_one":1,"fold_negative":-1,"fold_too_large":100}[fault]
    persist_original_data(loop,"orders",frame)
    recorded = []
    def forbid_model_save(*values, **options):
        recorded.append(True)
        raise AssertionError('Invalid original inputs cannot create a trained model')
    monkeypatch.setattr(ml, '_record_model', forbid_model_save)
    result=native_method_result(loop, tool, args).data
    assert "error" in result and "metrics" not in result
    assert not recorded
    expected_error = {
        'unknown_method': 'invalid_tool_arguments',
        'target_leakage': 'target_leakage',
        'bad_feature': 'invalid_feature_values',
        'missing_feature': 'invalid_features',
        'fold_one': 'invalid_tool_arguments',
        'fold_negative': 'invalid_tool_arguments',
        'fold_too_large': 'invalid_cv_folds',
    }[fault]
    assert result.get('code', result.get('error_type')) == expected_error
    assert not any(row['tool_name'] == tool for row in loop.context.analysis_state.tool_receipts)


@pytest.mark.parametrize("shape",["array","list"])
def test_shap_preserves_every_class_and_uses_explicit_equal_weight_aggregation(engine,monkeypatch,shape):
    import numpy as np,shap
    from data_agent.tools.ml import classification
    from data_agent.tools.statistics import shap_analysis
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(True));native_method_call(loop, 'classification', "orders","target","x,z","rf")
    values=np.tile(np.array([[[1,-3],[-2,4]]],dtype=float),(40,1,1))
    class Explainer:
        def __init__(self,model):pass
        def shap_values(self,frame):return values if shape=="array" else [values[:,:,i] for i in range(2)]
    monkeypatch.setattr(shap,"TreeExplainer",Explainer)
    result=json.loads(native_method_call(loop, 'shap_analysis', "orders","target"))
    assert result["aggregation"]=="equal_weight_mean_across_classes"
    assert result["per_class_importance"]==[{"label":2,"importance":[{"feature":"z","mean_abs_shap":2.0},{"feature":"x","mean_abs_shap":1.0}]},{"label":3,"importance":[{"feature":"z","mean_abs_shap":4.0},{"feature":"x","mean_abs_shap":3.0}]}]
    assert result["shap_importance"]==[{"feature":"z","mean_abs_shap":3.0},{"feature":"x","mean_abs_shap":2.0}]
    assert result["model_identity"]["feature_cols"]==["x","z"] and result["n_observations"]==40


@pytest.mark.parametrize("kind",["regression","binary","multiclass"])
def test_actual_tree_shap_keeps_supported_model_kind_labels_and_current_data(engine,kind):
    from data_agent.tools.ml import classification,regression_analysis
    from data_agent.tools.statistics import shap_analysis
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(kind!="regression",labels=(2,3,4) if kind=="multiclass" else (2,3)))
    trainer=regression_analysis if kind=="regression" else classification
    trained=json.loads(native_method_call(loop, trainer.__name__, "orders","target","x,z","rf"));assert "error" not in trained,trained
    result=json.loads(native_method_call(loop, 'shap_analysis', "orders","target"));assert "error" not in result,result
    assert result["status"]=="supported" and {row["feature"] for row in result["shap_importance"]}=={"x","z"}
    assert all(row["mean_abs_shap"]>=0 for row in result["shap_importance"])
    if kind!="regression":assert [row["label"] for row in result["per_class_importance"]]==([2,3,4] if kind=="multiclass" else [2,3])
    else:assert result["aggregation"]=="mean_abs_across_observations" and result["per_class_importance"]==[]


def test_trained_models_are_owned_by_session_even_for_identical_dataset_names_and_bytes(engine):
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.session.workspace import Workspace
    from data_agent.tools.ml import regression_analysis
    from data_agent.tools.statistics import shap_analysis
    from data_agent.tools.simulation import what_if_simulation
    loop,_=engine;frame=_ml_frame();persist_original_data(loop,"orders",frame)
    trained=json.loads(native_method_call(loop, 'regression_analysis', "orders","target","x,z","rf"));assert "error" not in trained
    from data_agent.agent.loop import AgentLoop
    # End the first controlled component turn before selecting another owner.
    loop._reset_turn_tracking()
    from tests.support.execution_authorization import FixedAuthorizationClient
    other=AgentLoop(client=object(),session_id='other_model_owner',
        auxiliary_llm_client=FixedAuthorizationClient(permitted=('shap_analysis','what_if_simulation')))
    persist_original_data(other,'orders',frame)
    with use_agent_context(other.context):
        result=json.loads(native_method_call(other, 'shap_analysis', "orders","target"))
        assert "error" in result and "shap_importance" not in result
        result=native_method_call(other, 'what_if_simulation', "orders",mode="predict",target_col="target",feature_changes='{"x":10}')
        assert result.startswith('Error:') and '已训练回归模型' in result
        other._reset_turn_tracking()
    from tests.support.publication_runtime import native_operation_request
    native_operation_request(loop, '解释本会话orders的当前回归模型。', ['shap_analysis'])
    result=json.loads(native_method_call(loop, 'shap_analysis', "orders","target"));assert "error" not in result


def test_shap_auto_requires_unique_current_model_and_explicit_kind_chooses_exact_estimator(engine):
    from data_agent.tools.ml import classification,regression_analysis
    from data_agent.tools.statistics import shap_analysis
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(True))
    native_method_call(loop, 'classification', "orders","target","x,z","rf");native_method_call(loop, 'regression_analysis', "orders","target","x,z","rf")
    auto=json.loads(native_method_call(loop, 'shap_analysis', "orders","target"));assert auto["error_type"]=="ambiguous_current_model"
    for kind in ("classification","regression"):
        result=json.loads(native_method_call(loop, 'shap_analysis', "orders","target",kind));assert "error" not in result,result
        assert result["model_identity"]["kind"]==kind and result["model_type"]==("RandomForestClassifier" if kind=="classification" else "RandomForestRegressor")


@pytest.mark.parametrize("tool,method",[("classification","rf"),("regression_analysis","linear"),("shap_analysis","rf")])
def test_ml_formal_plan_actual_method_product_and_persisted_answer(engine,tool,method):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_runtime import draft
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(tool!="regression_analysis"))
    params={"shap_output":"overall","model_kind":"classification"} if tool=="shap_analysis" else {"classification_method" if tool=="classification" else "regression_method":method,"model_output":"metrics","cv_folds":0}
    specs=[{"kind":"table" if tool=="shap_analysis" else "fit","scope":{"datasets":["orders"],"metrics":["target"],"parameters":params}}]
    if tool=="shap_analysis":
        prerequisite={"kind":"fit","scope":{"datasets":["orders"],"metrics":["target"],"parameters":{"classification_method":"rf","model_output":"metrics"}}}
        _s1_register(loop,"训练当前分类模型并解释各类贡献",[prerequisite,*specs])
        execute(loop,"classification",{"name":"orders","target_col":"target","features":"x,z","method":"rf"})
    else:_s1_register(loop,"交付指定模型实际留出评估",specs)
    args={"name":"orders","target_col":"target"}
    if tool!="shap_analysis":args.update(features="x,z",method=method)
    else:args["model_kind"]="classification"
    rid,result=execute(loop,tool,args);snapshot=component_snapshot(loop)
    selected = [c for c in snapshot.as_dict()['claims'] if c['id'] in declared_product_ids(snapshot.as_dict())]
    assert selected and any(c['basis_refs'][0]['tool_name'] == tool for c in selected)
    assert all(r['gap'] is None for r in snapshot.as_dict()['requirements'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert saved["body"]==body
    assert all(outcome['status']=='answered' for outcome in saved['requirement_outcomes'])
    assert {claim['id'] for claim in selected}.issubset({row['ref'] for row in saved['render_trace']
        if row['kind']=='claim' and row['disposition']=='accepted'})


@pytest.mark.parametrize("fault",["method","metric","metrics","predictions","cv","positive_class"])
def test_ml_tampered_native_method_or_original_holdout_cannot_close_fit(engine,fault,tmp_path,monkeypatch,original_rejections):
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    from copy import deepcopy
    from functools import wraps
    import hashlib
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;persist_original_data(loop,"orders",_ml_frame(True))
    scope={"datasets":["orders"],"metrics":["target"],"parameters":{"classification_method":"rf","model_output":"metrics","cv_folds":3}}
    _s1_register(loop,"交付原分类模型评估",[{"kind":"fit","scope":scope}])
    rid,result=execute(loop,"classification",{"name":"orders","target_col":"target","features":"x,z","method":"rf","cv_folds":3})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    detail_path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]
    before_bytes=detail_path.read_bytes();before_payload=json.loads(before_bytes)
    before_receipt=deepcopy(receipt)
    assert "sha256:"+hashlib.sha256(before_bytes).hexdigest()==before_receipt["detail_ref"]["sha256"]
    assert before_payload==result
    if fault=="method":result["method"]="LogisticRegression"
    if fault=="metric":result["target_col"]="cost"
    if fault=="metrics":result["metrics"]["accuracy"]=999
    if fault=="predictions":result["evaluation"]["y_pred"][0]=5
    if fault=="cv":result["cv"]["folds"]=2
    if fault=="positive_class":result["positive_class"]=2
    _tamper(loop,cfg,rid,result)
    after_bytes=detail_path.read_bytes();after_payload=json.loads(after_bytes)
    after_receipt=deepcopy(receipt)
    assert "sha256:"+hashlib.sha256(after_bytes).hexdigest()==after_receipt["detail_ref"]["sha256"]
    assert "sha256:"+hashlib.sha256(json.dumps(after_payload,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()==after_receipt["structured_result_sha256"]
    assert after_payload==result and after_payload!=before_payload and after_bytes!=before_bytes
    changed_path={"method":["method"],"metric":["target_col"],"metrics":["metrics","accuracy"],"predictions":["evaluation","y_pred",0],"cv":["cv","folds"],"positive_class":["positive_class"]}[fault]
    before_value=before_payload;after_value=after_payload
    for part in changed_path:before_value=before_value[part];after_value=after_value[part]
    assert before_value!=after_value
    actual_native=native._native_products;native_observations=[];actual_snapshot=None
    @wraps(actual_native)
    def observe_native(context, receipt, result, binding, **kwargs):
        observation={"arguments":{"session_id":context.session_id,"receipt_id":receipt["id"]}}
        try:
            value=actual_native(context,receipt,result,binding,**kwargs)
        except ContractError as exc:
            observation.update(status="rejected",exception_type=type(exc).__name__,code=exc.code,reason=str(exc))
            native_observations.append(observation)
            raise
        observation.update(status="returned",claim_ids=[c["id"] for c in value[0]],gaps=deepcopy(value[1]))
        native_observations.append(observation)
        return value
    monkeypatch.setattr(native,"_native_products",observe_native)
    try:
        actual_snapshot=component_snapshot(loop).as_dict();req=actual_snapshot["requirements"][0]
        from tests.test_native_publication_statistics import _declared_delivery_gap
        assert not [c for c in actual_snapshot['claims'] if c['id'] in declared_product_ids(actual_snapshot)] and _declared_delivery_gap(loop)=="failed",req
        target_rejections=[row for row in original_rejections if row['receipt_id']==rid]
        assert target_rejections and all(row['code']=='result_contract_mismatch' for row in target_rejections)
        assert not any(row['arguments'].get('receipt_id')==rid for row in native_observations)
    finally:
        _save_native_case_observation(tmp_path,loop,"ml-real-artifact-"+fault,fault=fault,receipt_id=rid,detail_path=str(detail_path),before_bytes_hex=before_bytes.hex(),before_raw_sha256=hashlib.sha256(before_bytes).hexdigest(),before_payload=before_payload,before_receipt=before_receipt,after_bytes_hex=after_bytes.hex(),after_raw_sha256=hashlib.sha256(after_bytes).hexdigest(),after_payload=after_payload,after_receipt=after_receipt,changed_path=changed_path,before_value=before_value,after_value=after_value,actual_snapshot=actual_snapshot,native_observations=native_observations,original_rejections=original_rejections)


@pytest.mark.parametrize("fault",["identity","model_key","kind","labels","aggregation","overall","observations"])
def test_shap_tampered_model_version_or_class_average_cannot_close_explanation(engine,fault,tmp_path,monkeypatch,original_rejections):
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    from copy import deepcopy
    from functools import wraps
    import hashlib
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;persist_original_data(loop,"orders",_ml_frame(True))
    specs=[{"kind":"fit","scope":{"datasets":["orders"],"metrics":["target"],"parameters":{"classification_method":"rf","model_output":"metrics"}}},
           {"kind":"table","scope":{"datasets":["orders"],"metrics":["target"],"parameters":{"model_kind":"classification","shap_output":"overall"}}}]
    declared=_s1_register(loop,"训练分类模型并交付全类别平均解释",specs)
    execute(loop,"classification",{"name":"orders","target_col":"target","features":"x,z","method":"rf"})
    rid,result=execute(loop,"shap_analysis",{"name":"orders","target_col":"target","model_kind":"classification"})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    detail_path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]
    before_bytes=detail_path.read_bytes();before_payload=json.loads(before_bytes)
    before_receipt=deepcopy(receipt)
    assert "sha256:"+hashlib.sha256(before_bytes).hexdigest()==before_receipt["detail_ref"]["sha256"]
    assert before_payload==result
    if fault=="identity":result["data_identity"]["version_id"]="old"
    if fault=="model_key":result["model_identity"]["model_key"]="foreign"
    if fault=="kind":result["model_identity"]["kind"]="regression"
    if fault=="labels":result["per_class_importance"].pop()
    if fault=="aggregation":result["aggregation"]="first_class"
    if fault=="overall":result["shap_importance"][0]["mean_abs_shap"]+=5
    if fault=="observations":result["n_observations"]=-1
    _tamper(loop,cfg,rid,result)
    after_bytes=detail_path.read_bytes();after_payload=json.loads(after_bytes)
    after_receipt=deepcopy(receipt)
    assert "sha256:"+hashlib.sha256(after_bytes).hexdigest()==after_receipt["detail_ref"]["sha256"]
    assert "sha256:"+hashlib.sha256(json.dumps(after_payload,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()==after_receipt["structured_result_sha256"]
    assert after_payload==result and after_payload!=before_payload and after_bytes!=before_bytes
    changed_path={"identity":["data_identity","version_id"],"model_key":["model_identity","model_key"],"kind":["model_identity","kind"],"labels":["per_class_importance"],"aggregation":["aggregation"],"overall":["shap_importance",0,"mean_abs_shap"],"observations":["n_observations"]}[fault]
    before_value=before_payload;after_value=after_payload
    for part in changed_path:before_value=before_value[part];after_value=after_value[part]
    assert before_value!=after_value
    actual_native=native._native_products;native_observations=[];actual_snapshot=None
    @wraps(actual_native)
    def observe_native(context, receipt, result, binding, **kwargs):
        observation={"arguments":{"session_id":context.session_id,"receipt_id":receipt["id"]}}
        try:
            value=actual_native(context,receipt,result,binding,**kwargs)
        except ContractError as exc:
            observation.update(status="rejected",exception_type=type(exc).__name__,code=exc.code,reason=str(exc))
            native_observations.append(observation)
            raise
        observation.update(status="returned",claim_ids=[c["id"] for c in value[0]],gaps=deepcopy(value[1]))
        native_observations.append(observation)
        return value
    monkeypatch.setattr(native,"_native_products",observe_native)
    try:
        actual_snapshot=component_snapshot(loop).as_dict();req=actual_snapshot["requirements"][0]
        from tests.test_native_publication_statistics import _declared_delivery_gap
        assert _declared_delivery_gap(loop,delivery_id=declared['deliveries'][1]['id'])=='failed',req
        assert after_receipt['data_identities']==before_receipt['data_identities'], 'This changes the original artifact; actual-source staleness has its separate witness.'
        assert all(c["basis_refs"][0]["tool_name"]!="shap_analysis" for c in actual_snapshot["claims"])
        assert any(c["basis_refs"][0]["tool_name"]=="classification" for c in [c for c in actual_snapshot['claims'] if c['id'] in declared_product_ids(actual_snapshot)])
        target_rejections=[row for row in original_rejections if row['receipt_id']==rid]
        assert target_rejections and all(row['code']=='result_contract_mismatch' for row in target_rejections)
        assert not any(row['arguments'].get('receipt_id')==rid for row in native_observations)
    finally:
        _save_native_case_observation(tmp_path,loop,"shap-real-artifact-"+fault,fault=fault,receipt_id=rid,detail_path=str(detail_path),before_bytes_hex=before_bytes.hex(),before_raw_sha256=hashlib.sha256(before_bytes).hexdigest(),before_payload=before_payload,before_receipt=before_receipt,after_bytes_hex=after_bytes.hex(),after_raw_sha256=hashlib.sha256(after_bytes).hexdigest(),after_payload=after_payload,after_receipt=after_receipt,changed_path=changed_path,before_value=before_value,after_value=after_value,actual_snapshot=actual_snapshot,native_observations=native_observations,original_rejections=original_rejections)


def test_ml_current_subset_features_are_reused_by_predict_and_stale_model_is_not_selected(engine):
    from data_agent.tools.ml import regression_analysis,classification
    from data_agent.tools.statistics import shap_analysis
    from data_agent.tools.simulation import what_if_simulation
    loop,_=engine;frame=_ml_frame();persist_original_data(loop,"orders",frame)
    native_method_call(loop, 'regression_analysis', "orders","target","x","linear")
    predicted=native_method_call(loop, 'what_if_simulation', "orders",mode="predict",target_col="target",feature_changes='{"x":0}')
    assert predicted.data["model_identity"]["feature_cols"]==["x"] and predicted.data["impact"]["absolute"]==0
    from tests.support.source_units import changed_original_data
    from tests.support.publication_runtime import native_operation_request
    with changed_original_data(loop,'orders',_ml_frame(True)) as reopened:
        native_operation_request(reopened,'核当前orders的target；旧回归模型不可冒用当前版本，使用当前分类模型后才解释。',['shap_analysis','classification'])
        stale=json.loads(native_method_call(reopened,'shap_analysis','orders','target','regression'))
        assert stale['error_type']=='stale_model_data_identity'
        native_method_call(reopened,'classification','orders','target','x,z','rf')
        current=json.loads(native_method_call(reopened,'shap_analysis','orders','target'))
        assert current['model_identity']['kind']=='classification'


@pytest.mark.parametrize("method",["auto","logistic","rf"])
def test_ml_multiclass_string_labels_keep_all_class_metrics_and_coefficients(engine,method):
    from data_agent.tools.ml import classification
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(True,labels=("beta","alpha","gamma")))
    result=json.loads(native_method_call(loop, 'classification', "orders","target","x,z",method,3))
    assert [r["label"] for r in result["label_mapping"]]==["alpha","beta","gamma"] and result["positive_class"] is None
    assert [r["label"] for r in result["class_metrics"]]==["alpha","beta","gamma"]
    if method=="logistic":assert [r["label"] for r in result["coefficients_by_class"]]==["alpha","beta","gamma"]


@pytest.mark.parametrize("fault",["bad_json","nonobject","missing_column","unknown_agg","nonpositive_window","negative_lag","unknown_type","collision"])
def test_feature_invalid_declared_input_is_atomic_and_cannot_report_a_fake_column(engine,fault):
    from data_agent.tools.derive_features import derive_features
    loop,_=engine;frame=pd.DataFrame({"x":[1.,2.,3.],"group":["A","B","A"]})
    kind="rolling_features";columns="x";params='{"window":2}'
    if fault=="bad_json":params="{"
    if fault=="nonobject":params="[]"
    if fault=="missing_column":columns="absent"
    if fault=="unknown_agg":params='{"agg":"typo"}'
    if fault=="nonpositive_window":params='{"window":0}'
    if fault=="negative_lag":kind="lag_features";params='{"lag_periods":[-1]}'
    if fault=="unknown_type":kind="typo"
    if fault=="collision":frame["x_rolling2_mean"]=[99.,99.,99.]
    persist_original_data(loop,"orders",frame);before=loop.context.workspace._publication_data_identity("orders");names=loop.context.workspace._publication_source_identities()
    result=json.loads(native_method_call(loop, 'derive_features', "orders",kind,columns,params,"features"))
    assert "error" in result and "new_columns" not in result,result
    assert loop.context.workspace._publication_source_identities()==names and loop.context.workspace._publication_data_identity("orders")==before
    pd.testing.assert_frame_equal(read_original_frame(loop,"orders"),frame)


@pytest.mark.parametrize("kind,columns,params,expected",[
    ("lag_features","x",'{"lag_periods":[1,2]}',{"x_lag1":[None,1.,2.],"x_lag2":[None,None,1.]}),
    ("rolling_features","x",'{"window":2,"agg":"mean"}',{"x_rolling2_mean":[1.,1.5,2.5]}),
    ("rolling_features","x",'{"window":2,"agg":"std"}',{"x_rolling2_std":[None,2**-.5,2**-.5]}),
    ("rolling_features","x",'{"window":2,"agg":"min"}',{"x_rolling2_min":[1.,1.,2.]}),
    ("rolling_features","x",'{"window":2,"agg":"max"}',{"x_rolling2_max":[1.,2.,3.]}),
    ("ratio_features","",'{"numerator":"x","denominator":"den"}',{"x_div_den":[.5,None,1.5]}),
    ("bin_features","x",'{"bins":[0,2,4],"labels":["low","high"]}',{"x_binned":["low","low","high"]}),
    ("onehot_encoding","group",'{"drop_first":true}',{"group_B":[False,True,False]}),
    ("onehot_encoding","group",'{"drop_first":false}',{"group_A":[True,False,True],"group_B":[False,True,False]}),
    ("onehot_encoding","group",'{"drop_first":"true"}',{"group_B":[False,True,False]}),
    ("time_features","day","",{"day_year":[2026,2026,2026],"day_month":[10,10,10],"day_day":[10,9,11],"day_dayofweek":[5,4,6],"day_quarter":[4,4,4],"day_is_weekend":[1,0,1]}),
])
def test_feature_all_existing_modes_produce_exact_columns_and_preserve_parent_source(engine,kind,columns,params,expected):
    from data_agent.tools.derive_features import derive_features
    loop,_=engine;frame=pd.DataFrame({"x":[1.,2.,3.],"den":[2.,0.,2.],"group":["A","B","A"],"day":["2026-10-10","2026-10-09","2026-10-11"]})
    persist_original_data(loop,"orders",frame);identity=loop.context.workspace._publication_data_identity("orders")
    result=json.loads(native_method_call(loop, 'derive_features', "orders",kind,columns,params,"features"));assert "error" not in result,result
    output=read_original_frame(loop,"features")
    assert set(result["new_columns"])==set(expected) and all(col in output for col in result["new_columns"])
    for col,values in expected.items():
        actual=[None if pd.isna(v) else v for v in output[col].tolist()]
        for a,b in zip(actual,values):
            if isinstance(b,float):assert a==pytest.approx(b)
            else:assert a==b
    pd.testing.assert_frame_equal(output[frame.columns],frame)
    pd.testing.assert_frame_equal(read_original_frame(loop,"orders"),frame)
    assert loop.context.workspace._publication_data_identity("orders")==identity
    child=loop.context.workspace._publication_data_identity("features")
    assert child["parent_version_ids"]==[identity["version_id"]] and child["source_origins"]==identity["source_origins"]
    assert result["source_data_identity"]==identity and result["data_identity"]==child
    from data_agent.session.workspace import persisted_receipt_identity_matches
    assert persisted_receipt_identity_matches(loop.session_id, 'orders', identity)
    assert persisted_receipt_identity_matches(loop.session_id, 'features', child)
    assert result["parameters"]==json.loads(params or '{}')
    from tests.support.publication_inputs import verified_dispatch_original
    from data_agent.session.workspace import Workspace
    receipt = next(r for r in reversed(loop.context.analysis_state.tool_receipts) if r['tool_name']=='derive_features')
    binding, _ = verified_dispatch_original(loop, receipt)
    assert binding['method_parameters']['feature_type']==kind
    assert binding['method_parameters']['params']==params
    assert binding['operation_binding']['source_data_identities']=={'orders':identity}
    assert receipt['data_identities']['features']==child
    from data_agent.agent.publication.facts import resolve_source_operation
    effect=resolve_source_operation(session_id=loop.session_id,receipt_id=receipt['id'])
    assert effect['object']=={'kind':'dataset','name':'features','identity':child}
    restored = Workspace()
    assert restored.restore_persisted_snapshot(loop.session_id,'features')
    pd.testing.assert_frame_equal(restored.get('features'),output)
    if kind in {"lag_features","rolling_features"}:assert result["row_order"]=="existing_dataset_order" and "排序" in " ".join(result["limitations"])


@pytest.mark.parametrize('phase',['snapshot_write','metadata_write','cold_readback'])
def test_feature_durability_failure_reaches_the_write_and_preserves_parent_namespace(engine,monkeypatch,phase):
    from copy import deepcopy
    import data_agent.session.workspace as module
    from data_agent.session.workspace import Workspace
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg=engine
    frame=pd.DataFrame({'x':[1.,2.,3.]})
    persist_original_data(loop,'orders',frame)
    native_operation_request(loop,'从orders的x按原行序派生两行窗口均值，保存为features。',['derive_features'])
    namespace=deepcopy(loop.context.workspace._publication_source_identities())
    original_files={path:path.read_bytes() for path in (cfg.sessions_resolved/loop.session_id/'data').iterdir() if path.is_file()}
    meta=cfg.sessions_resolved/loop.session_id/'workspace_meta.json';meta_raw=meta.read_bytes()
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    hit=[]
    method={'snapshot_write':'persist_dataset','metadata_write':'save_meta','cold_readback':'_read_persisted_snapshot'}[phase]
    owner=module if phase=='cold_readback' else Workspace
    original=getattr(owner,method)
    def fail_after_write(*args,**kwargs):
        value=original(*args,**kwargs)
        if (phase=='snapshot_write' and args[2]=='features') or phase=='metadata_write':
            assert args[0].get_data_identity('features')
            hit.append(phase)
            raise OSError('feature durability fault after actual write')
        if phase=='cold_readback' and args[1]=='features':
            assert value is not None
            hit.append(phase)
            return None
        return value
    monkeypatch.setattr(owner,method,fail_after_write)
    with pytest.raises((OSError,ValueError),match='feature durability fault|派生对象的实际快照'):
        native_tool_receipt(loop,'direct','derive_features',{'name':'orders','feature_type':'rolling_features',
            'columns':'x','params':'{"window":2}','save_as':'features'})
    assert hit==[phase]
    assert loop.context.workspace._publication_source_identities()==namespace
    assert loop.context.analysis_state.tool_receipts==receipts
    assert meta.read_bytes()==meta_raw
    assert {path:path.read_bytes() for path in meta.parent.joinpath('data').iterdir() if path.is_file()}==original_files
    pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),frame)


@pytest.mark.parametrize("tool",["classification","regression_analysis"])
@pytest.mark.parametrize("folds,valid",[(0,True),(2,True),(3,True),(1,False),(-1,False),(True,False),(2.5,False)])
def test_ml_public_cv_schema_and_business_scope_share_the_actual_input_boundary(engine,tool,folds,valid):
    from jsonschema import Draft7Validator
    from data_agent.tools.registry import registry
    from data_agent.agent.delivery_contracts import business_scope_schema
    args={"name":"orders","target_col":"target","cv_folds":folds}
    assert Draft7Validator(registry.get(tool).parameters).is_valid(args) is valid
    scope={"datasets":["orders"],"parameters":{"cv_folds":folds}}
    assert Draft7Validator(business_scope_schema()).is_valid(scope) is valid


@pytest.mark.parametrize("values,constraints",[([100.,100.],'{"A":{"max":5}}'),([100.,100.],'{"B":{"max":5}}')])
def test_optimize_does_not_deliver_redistributed_out_of_bounds_candidate(engine,values,constraints):
    from data_agent.tools.simulation import what_if_simulation
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"group":["A","B"],"amount":values}))
    raw=native_method_call(loop, 'what_if_simulation', "orders",mode="optimize",target_metric="amount",dimension="group",goal_pct=100,constraints=constraints)
    result=raw.data if hasattr(raw,"data") else json.loads(raw)
    assert result["status"]=="candidate_not_found"
    assert result["breakdown"]==[] and result.get("feasible") is not True
    assert "不可行" not in getattr(raw,"summary","")


@pytest.mark.parametrize("values,constraints,goal",[([0.,100.],"",10),([-1.,100.],"",10),([100.,100.],"[]",10),([100.,100.],'{"A":{"max":-101}}',10),([100.,100.],'{"missing":{"max":5}}',10),([100.,100.],'{"A":{"max":true}}',10),([100.,100.],"",float("inf"))])
def test_optimize_rejects_invalid_basis_or_constraint(engine,values,constraints,goal):
    from data_agent.tools.simulation import what_if_simulation
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"group":["A","B"],"amount":values}))
    import math
    if math.isfinite(goal):
        raw=native_method_call(loop, 'what_if_simulation', "orders",mode="optimize",target_metric="amount",dimension="group",goal_pct=goal,constraints=constraints)
    else:
        # Infinity is not a JSON proposal. Exercise the real public argument
        # validator before frame serialization/dispatch, retaining the value.
        from data_agent.tools.registry import registry
        before = loop.context.workspace._publication_source_identities()
        raw = registry.execute('what_if_simulation', {'name':'orders','mode':'optimize',
            'target_metric':'amount','dimension':'group','goal_pct':goal,'constraints':constraints})
        assert raw.data['error_type'] == 'invalid_tool_arguments'
        assert any(error['path']==['goal_pct'] for error in raw.data['details'])
        assert loop.context.workspace._publication_source_identities() == before
        assert not loop.context.analysis_state.tool_receipts
    result=raw.data if hasattr(raw,"data") else json.loads(raw)
    assert "error" in result and "breakdown" not in result


@pytest.mark.parametrize("goal",[10.,-20.])
def test_optimize_legal_candidate_retains_exact_arithmetic_and_actual_method(engine,goal):
    from data_agent.tools.simulation import what_if_simulation
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"group":["A","B"],"amount":[100.,200.]}))
    result=native_method_call(loop, 'what_if_simulation', "orders",mode="optimize",target_metric="amount",dimension="group",goal_pct=goal).data
    assert result["status"]=="candidate_verified" and result["method"]=="share_allocation_sequential_clipping"
    assert result["projected"]==pytest.approx(300*(1+goal/100))
    assert sum(r["required_change"] for r in result["breakdown"])==pytest.approx(3*goal)
    for row in result["breakdown"]:
        assert row["min_pct"]<=row["required_pct"]<=row["max_pct"]
        assert row["required_change"]==pytest.approx(row["current"]*row["required_pct"]/100)


@pytest.mark.parametrize("fault",["out_of_bounds","target_not_met","wrong_goal","wrong_constraint"])
def test_optimize_receipt_adapter_rechecks_candidate_instead_of_trusting_feasible(engine,monkeypatch,fault,tmp_path):
    from data_agent.tools.registry import registry,ToolResult
    from data_agent.agent.publication.contracts import ContractError
    from copy import deepcopy
    import hashlib
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"group":["A","B"],"amount":[100.,100.]}))
    tool=registry.get("what_if_simulation");original=tool.func
    cfg=engine[1];producer_observations=[];recorded=None;actual_error=None
    from functools import wraps
    @wraps(original)
    def corrupted(**kw):
        raw=original(**kw);result=raw.data
        before_payload=deepcopy(result);before_summary=raw.summary
        observation=dict(actual_arguments=deepcopy(kw),before_payload=before_payload,before_summary=before_summary,before_canonical_payload_sha256=hashlib.sha256(json.dumps(before_payload,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest(),position="actual original producer returned; mutation before ToolResult return and original receipt recording")
        producer_observations.append(observation)
        if fault=="out_of_bounds":result["breakdown"][0]["required_pct"]=101
        elif fault=="target_not_met":result["projected"]+=1
        elif fault=="wrong_goal":result["goal_pct"]=11
        else:result["constraints"]={"A":{"max":5}}
        changed_path={"out_of_bounds":["breakdown",0,"required_pct"],"target_not_met":["projected"],"wrong_goal":["goal_pct"],"wrong_constraint":["constraints"]}[fault]
        before_value=before_payload;after_value=result
        for key in changed_path:before_value=before_value[key];after_value=after_value[key]
        observation.update(after_payload=deepcopy(result),changed_path=changed_path,before_value=deepcopy(before_value),after_value=deepcopy(after_value),mutation_hit=before_value!=after_value,returned_summary="candidate")
        return ToolResult(summary="candidate",data=result)
    monkeypatch.setattr(tool,"func",corrupted)
    try:
        rid,result=execute(loop,"what_if_simulation",{"name":"orders","mode":"optimize","target_metric":"amount","dimension":"group","goal_pct":10})
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
        path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"];raw_bytes=path.read_bytes()
        recorded=dict(receipt=deepcopy(receipt),path=str(path),bytes_hex=raw_bytes.hex(),raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),payload=json.loads(raw_bytes))
        assert "sha256:"+recorded["raw_sha256"]==receipt["detail_ref"]["sha256"]
        assert len(producer_observations)==1 and producer_observations[0]["mutation_hit"]
        assert recorded["payload"]==producer_observations[0]["after_payload"]==result
        with pytest.raises(ValueError,match="分配|候选") as rejected:
            try:
                resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
            except Exception as error:
                actual_error=dict(exception_type=type(error).__name__,code=getattr(error,"code",None),reason=str(error),call=dict(session_id=loop.session_id,receipt_id=rid),returned_products=False)
                raise
        actual_error=dict(exception_type=type(rejected.value).__name__,code=getattr(rejected.value,"code",None),reason=str(rejected.value),call=dict(session_id=loop.session_id,receipt_id=rid),returned_products=False)
        assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"
    finally:
        _save_native_case_observation(tmp_path,loop,"allocation-producer-mutation-"+fault,fault=fault,injection_position="real producer return before original receipt",producer_observations=producer_observations,recorded=recorded,actual_error=actual_error)


@pytest.mark.parametrize("case",["forward","eleven","numeric","reverse","zero_reverse","zero_target","unknown_dimension","ambiguous_dimension","missing_dimension","missing_metric","infinite","bad_target"])
def test_sensitivity_arithmetic_original_records_complete_groups_and_unknown(engine,case):
    from data_agent.tools.simulation import _sensitivity
    frame=pd.DataFrame({"group":["A","B"],"amount":[100.,200.]})
    change,target,selected=10,"",""
    if case=="eleven":frame=pd.DataFrame({"group":[str(i) for i in range(11)],"amount":[100.]*11})
    if case=="numeric":frame["group"]=[1,2];selected="1"
    if case in {"reverse","zero_reverse","zero_target"}:target="600";change=0
    if case in {"zero_reverse","zero_target"}:frame["amount"]=[100.,-100.];target="100" if case=="zero_reverse" else "0"
    if case=="unknown_dimension":selected="absent"
    if case=="ambiguous_dimension":frame["group"]=[1,"1"];selected="1"
    if case=="missing_dimension":frame.loc[0,"group"]=None
    if case=="missing_metric":frame.loc[0,"amount"]=float("nan")
    if case=="infinite":change=float("inf")
    if case=="bad_target":target="nan"
    raw=_sensitivity(frame,"orders","amount","group",change,target,selected)
    if case in {"unknown_dimension","ambiguous_dimension","missing_dimension","missing_metric","infinite","bad_target"}:
        assert "error" in json.loads(str(raw)).keys();return
    data=raw.data
    assert data["claim_ceiling"]=="arithmetic_scenario" and data["dimension"]=="group"
    assert len(data["breakdown"])==len(frame)
    assert set(data["basis_by_dimension"])=={str(v) for v in frame["group"]}
    if target:
        baseline=float(frame["amount"].sum());gap=float(target)-baseline
        assert data["baseline_total"]==baseline and data["gap"]==gap and data["target"]==float(target)
        if case=="zero_reverse":
            assert data["required_total_pct"] is None and data["status"]=="limited"
            assert all(r["required_change"] is None and r["required_pct"] is None for r in data["breakdown"])
        else:assert sum(r["required_change"] for r in data["breakdown"])==pytest.approx(gap)
    else:
        expected=[v*(1+change/100) if not selected or str(k)==selected else v for k,v in zip(frame["group"],frame["amount"])]
        assert data["baseline"]["total"]==float(frame["amount"].sum())
        assert data["projected"]["total"]==pytest.approx(sum(expected))
        assert data["impact"]["absolute"]==pytest.approx(sum(expected)-frame["amount"].sum())
        assert sum(r["change"] for r in data["breakdown"])==pytest.approx(data["impact"]["absolute"])


@pytest.mark.parametrize("fault",["missing_group","wrong_parameter","wrong_total","false_known"])
def test_sensitivity_native_rejects_tampered_scenario_contract(engine,fault,monkeypatch,tmp_path):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    import hashlib
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"group":["A","B"],"amount":[100.,-100.]}))
    args={"name":"orders","mode":"sensitivity","metric":"amount","dimension":"group","target_value":"100"}
    rid,_=execute(loop,"what_if_simulation",args)
    original=native.load_receipt_result
    cfg=engine[1];load_observations=[];actual_error=None
    def changed(**kw):
        context,receipt,result,binding=original(**kw)
        before_payload=deepcopy(result)
        observation=dict(actual_arguments=deepcopy(kw),context_session_id=context.session_id,receipt=deepcopy(receipt),binding=deepcopy(binding),before_payload=before_payload,position="actual load returned original bytes/receipt/binding, then original deepcopy payload mutation; no file rewrite")
        load_observations.append(observation)
        path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"];original_bytes=path.read_bytes()
        observation.update(original_path=str(path),original_bytes_hex=original_bytes.hex(),original_raw_sha256=hashlib.sha256(original_bytes).hexdigest())
        assert "sha256:"+hashlib.sha256(original_bytes).hexdigest()==receipt["detail_ref"]["sha256"]
        assert json.loads(original_bytes)==before_payload
        result=deepcopy(result)
        if fault=="missing_group":result["breakdown"].pop()
        elif fault=="wrong_parameter":result["scenario_parameters"]["simulation_target"]=200
        elif fault=="wrong_total":result["baseline_total"]=100
        else:result["breakdown"][0]["required_change"]=0
        changed_path={"missing_group":["breakdown"],"wrong_parameter":["scenario_parameters","simulation_target"],"wrong_total":["baseline_total"],"false_known":["breakdown",0,"required_change"]}[fault]
        before_value=before_payload;after_value=result
        for key in changed_path:before_value=before_value[key];after_value=after_value[key]
        observation.update(after_payload=deepcopy(result),after_in_memory_payload_sha256=hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest(),changed_path=changed_path,before_value=deepcopy(before_value),after_value=deepcopy(after_value),mutation_hit=before_value!=after_value,original_file_unchanged=path.read_bytes()==original_bytes)
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    try:
        with pytest.raises(ValueError) as rejected:
            try:
                native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
            except Exception as error:
                actual_error=dict(exception_type=type(error).__name__,code=getattr(error,"code",None),reason=str(error),call=dict(session_id=loop.session_id,receipt_id=rid),returned_products=False)
                raise
        actual_error=dict(exception_type=type(rejected.value).__name__,code=getattr(rejected.value,"code",None),reason=str(rejected.value),call=dict(session_id=loop.session_id,receipt_id=rid),returned_products=False)
        assert load_observations and all(o["mutation_hit"] and o["original_file_unchanged"] for o in load_observations)
        assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"
    finally:
        _save_native_case_observation(tmp_path,loop,"sensitivity-load-mutation-"+fault,fault=fault,receipt_id=rid,injection_position="after actual original reader return",load_observations=load_observations,actual_error=actual_error)


@pytest.mark.parametrize("case",["same_dimension_metric","integer_overflow"])
def test_sensitivity_preserves_original_dimension_identity_and_numeric_sum(engine,case):
    from data_agent.tools.simulation import _sensitivity
    if case=="same_dimension_metric":
        raw=_sensitivity(pd.DataFrame({"amount":[1,2]}),"orders","amount","amount",10,"","1")
        assert raw.data["projected"]["total"]==pytest.approx(3.1)
        assert list(raw.data["basis_by_dimension"])==["1","2"]
    else:
        raw=_sensitivity(pd.DataFrame({"group":["A","A"],"amount":[9_000_000_000_000_000_000]*2}),"orders","amount","group",10,"","")
        assert raw.data["baseline"]["total"]==1.8e19
        assert raw.data["projected"]["total"]==pytest.approx(1.98e19)


@pytest.mark.parametrize("changes",['[]','{}','{"x":true}','{"x":"10"}','{"x":NaN}','{"unknown":10}'])
def test_model_scenario_rejects_invalid_change_object_without_inventing_method(engine,changes):
    from data_agent.tools.simulation import what_if_simulation
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(False))
    execute(loop,"regression_analysis",{"name":"orders","target_col":"target","features":"x,z","method":"rf"})
    raw=native_method_call(loop, 'what_if_simulation', "orders",mode="predict",target_col="target",feature_changes=changes)
    assert "error" in str(raw).lower(),raw


def test_model_scenario_native_binds_actual_current_model_and_mean_predictions(engine):
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(False))
    specs=[{"kind":"scenario","scope":{"datasets":["orders"],"metrics":["target"],"parameters":{"simulation_mode":"predict","simulation_feature_changes":{"x":10},"simulation_output":output}}} for output in ("baseline","projected","impact")]
    _s1_register(loop,"当前模型的x加10%算术情景",specs)
    execute(loop,"regression_analysis",{"name":"orders","target_col":"target","features":"x,z","method":"rf"})
    rid,result=execute(loop,"what_if_simulation",{"name":"orders","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"})
    pred=result["scenario_predictions"];n=result["effective_rows"]
    assert n==len(pred["baseline"])==len(pred["projected"])
    assert result["baseline"]==round(sum(pred["baseline"])/n,4)
    assert result["projected"]==round(sum(pred["projected"])/n,4)
    host=component_snapshot(loop).as_dict()
    selected=[c for c in host['claims'] if c['id'] in declared_product_ids(host)]
    assert len(selected)==3 and all(c['basis_refs'][0]['tool_name']=='what_if_simulation' for c in selected)
    from pathlib import Path
    from data_agent.config import get_config
    (get_config().sessions_resolved/loop.session_id/'model-scenario-original-observation.json').write_text(
        json.dumps({'result':result,'selected':selected,'host':host},ensure_ascii=False,indent=2),encoding='utf-8')
    selected_outputs = {c['basis_refs'][0]['result_path'][-1]:c['value'] for c in selected}
    assert selected_outputs == {key:result[key] for key in ('baseline','projected','impact')}
    baseline_mean=sum(pred['baseline'])/n;projected_mean=sum(pred['projected'])/n
    assert result['impact']=={'absolute':round(projected_mean-baseline_mean,4),
                             'relative_pct':round((projected_mean-baseline_mean)/abs(baseline_mean)*100,2)}
    assert all(req['gap'] is None for req in host['requirements'])


@pytest.mark.parametrize("fault",["identity","parameters","mean","missing_prediction"])
def test_model_scenario_tampered_identity_parameters_or_predictions_rejected(engine,monkeypatch,fault,tmp_path):
    from copy import deepcopy
    from data_agent.agent.publication import native
    from data_agent.agent.publication.contracts import ContractError
    import hashlib
    loop,_=engine;persist_original_data(loop,"orders",_ml_frame(False))
    execute(loop,"regression_analysis",{"name":"orders","target_col":"target","features":"x,z","method":"rf"})
    rid,_=execute(loop,"what_if_simulation",{"name":"orders","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"})
    original=native.load_receipt_result
    cfg=engine[1];load_observations=[];actual_error=None
    def changed(**kw):
        context,receipt,result,binding=original(**kw)
        before_payload=deepcopy(result)
        observation=dict(actual_arguments=deepcopy(kw),context_session_id=context.session_id,receipt=deepcopy(receipt),binding=deepcopy(binding),before_payload=before_payload,position="actual load returned original bytes/receipt/binding, then original deepcopy payload mutation; no file rewrite")
        load_observations.append(observation)
        path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"];original_bytes=path.read_bytes()
        observation.update(original_path=str(path),original_bytes_hex=original_bytes.hex(),original_raw_sha256=hashlib.sha256(original_bytes).hexdigest())
        assert "sha256:"+hashlib.sha256(original_bytes).hexdigest()==receipt["detail_ref"]["sha256"]
        assert json.loads(original_bytes)==before_payload
        result=deepcopy(result)
        if fault=="identity":result["model_identity"]["model_key"]="another_session"
        elif fault=="parameters":result["feature_changes"]["x"]=20
        elif fault=="mean":result["projected"]+=1
        else:result["scenario_predictions"]["projected"].pop()
        changed_path={"identity":["model_identity","model_key"],"parameters":["feature_changes","x"],"mean":["projected"],"missing_prediction":["scenario_predictions","projected"]}[fault]
        before_value=before_payload;after_value=result
        for key in changed_path:before_value=before_value[key];after_value=after_value[key]
        observation.update(after_payload=deepcopy(result),after_in_memory_payload_sha256=hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest(),changed_path=changed_path,before_value=deepcopy(before_value),after_value=deepcopy(after_value),mutation_hit=before_value!=after_value,original_file_unchanged=path.read_bytes()==original_bytes)
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    try:
        with pytest.raises(ValueError) as rejected:
            try:
                native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
            except Exception as error:
                actual_error=dict(exception_type=type(error).__name__,code=getattr(error,"code",None),reason=str(error),call=dict(session_id=loop.session_id,receipt_id=rid),returned_products=False)
                raise
        actual_error=dict(exception_type=type(rejected.value).__name__,code=getattr(rejected.value,"code",None),reason=str(rejected.value),call=dict(session_id=loop.session_id,receipt_id=rid),returned_products=False)
        assert load_observations and all(o["mutation_hit"] and o["original_file_unchanged"] for o in load_observations)
        assert isinstance(rejected.value,ContractError) and rejected.value.code=="result_contract_mismatch"
    finally:
        _save_native_case_observation(tmp_path,loop,"model-scenario-load-mutation-"+fault,fault=fault,receipt_id=rid,injection_position="after actual original reader return",load_observations=load_observations,actual_error=actual_error)
