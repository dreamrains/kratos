from tests.support.review_observation import observe_review
from tests.support.publication_runtime import published_refs
from tests.test_trusted_publication_semantics import engine
"""Publication contract tests: inference. Shared fixtures have one owner."""
from data_agent.agent.publication.contracts import encode
import json
import pytest
from tests.support.publication_runtime import _NativeProductModel
from tests.test_trusted_publication_runtime import _s3_distribution_id_save

@pytest.mark.parametrize("case",["complete","singletons","missing_cell"])
def test_normal_app_did_actual_upload_plan_and_persisted_inference_boundary(engine,case):
    import io,hashlib
    from tests.test_trusted_publication_native_families import _did_frame
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    _,cfg=engine
    content="分析上传数据，将其命名为experiment，按treat和period的0/1四组报告outcome的DID点估计及95%区间；平行趋势未验证。"
    scope={"datasets":["experiment"],"metrics":["outcome"],"parameters":{"causal_method":"did"}}
    specs=[{"kind":"measurement","scope":dict(scope,quantity="value",parameters={"causal_method":"did","causal_output":"effect"})},
           {"kind":"table","scope":dict(scope,parameters={"causal_method":"did","causal_output":"confidence_interval"})}]
    script=_NativeProductModel(content,"experiment","causal_analysis",{"name":"experiment","treatment_col":"treat","outcome_col":"outcome","time_col":"period"},specs,expected_result_available=case=='complete')
    manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script)
    app=create_app();app.config['agent_manager']=manager
    data=_did_frame(missing=(1,1) if case=="missing_cell" else None,singleton=case=="singletons").to_csv(index=False).encode('utf-8')
    sid="s3_did_"+case
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(data),'experiment.csv')},content_type='multipart/form-data').get_json()
        assert ticket['sha256']=='sha256:'+hashlib.sha256(data).hexdigest();script.ticket=ticket
        response=http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]})
        assert response.status_code==200
        events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends=[d for e,d in events if e=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed',events
        refreshed=http.get('/api/sessions/'+sid).get_json()
    saved=load_session(sid)['messages'][-1];answer=read_answer(sid,saved['answer_ref'])
    assert answer['body']==saved['content']==ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status']=={'complete':'answered','singletons':'partial','missing_cell':'partial'}[case]
    req=answer['source_snapshot']['requirements'][0]
    facts={c['basis_refs'][0]['result_path'][0]:c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim')}
    assert facts['did_effect']['value']==(None if case=='missing_cell' else 4)
    assert facts['ci_95']['value']==([.08,7.92] if case=='complete' else None)
    assert [name for name in script.calls if name!="tool_search"]==["start_analysis",'causal_analysis']
    assert any(m.get('answer_ref')==saved['answer_ref'] for m in refreshed['messages'])
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name']=='causal_analysis')
    assert receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]


@pytest.mark.parametrize("case",["auto","ttest","mannwhitneyu","chi2","paired","one_pair","degenerate"])
def test_normal_app_ab_actual_upload_formal_method_plan_and_persisted_inference(engine,case):
    import io,hashlib
    import pandas as pd
    from tests.test_trusted_publication_native_families import _ab_frame
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine
    method=case if case in {"auto","ttest","mannwhitneyu","chi2"} else "ttest"
    frame=_ab_frame(case)
    if case in {"auto","ttest","mannwhitneyu"}:frame=_ab_frame()
    if case=="chi2":frame=pd.DataFrame({"group":["A"]*10+["B"]*10,"amount":[0]*8+[1]*2+[0]*2+[1]*8})
    content=f"分析上传数据，将其命名为experiment；用{method}报告amount两组差值及p值，按实际配对设计保留未知。"
    scope={"datasets":["experiment"],"metrics":["amount"]};params={"ab_method":method}
    specs=[{"kind":"measurement","scope":dict(scope,quantity="value",parameters=dict(params,ab_output="p_value"))}]
    specs.append({"kind":"table","scope":dict(scope,parameters=dict(params,ab_output="contingency"))} if case=="chi2" else {"kind":"measurement","scope":dict(scope,quantity="difference",parameters=dict(params,ab_output="difference"))})
    args={"name":"experiment","group_col":"group","metric_col":"amount","method":method}
    if case in {"paired","one_pair"}:args["unit_col"]="unit"
    script=_NativeProductModel(content,"experiment","ab_test",args,specs,expected_result_available=case not in {'one_pair','degenerate'})
    manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script)
    app=create_app();app.config["agent_manager"]=manager
    data=frame.to_csv(index=False).encode("utf-8");sid="s3_ab_"+case
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["filename"]=="experiment.csv" and ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();script.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        assert response.status_code==200
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    status="partial" if case in {"one_pair","degenerate"} else "answered"
    assert answer["requirement_outcomes"][0]["status"]==status
    req=answer["source_snapshot"]["requirements"][0]
    claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    pvalue=next(c for c in claims if c["basis_refs"][0]["result_path"]==["test","p_value"])
    assert pvalue["unit"]=="无量纲"
    if status=="partial":assert pvalue["value"] is None and "未知" in answer["body"]
    elif case=="chi2":assert pvalue["value"]==.025347
    elif case=="mannwhitneyu":assert pvalue["value"]==.1
    elif case=="paired":assert pvalue["value"]==.12169
    else:assert pvalue["value"]==.021312
    if case!="chi2":
        effect=next(c for c in claims if c["basis_refs"][0]["result_path"]==["difference","absolute"])
        assert effect["value"]==(1 if status=="partial" else 3)
    assert [name for name in script.calls if name!="tool_search"]==["start_analysis","ab_test"]
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="ab_test")
    assert receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported"
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


@pytest.mark.parametrize("case",["classification_auto","classification_logistic","classification_rf","regression_auto","regression_linear","regression_rf","regression_gbrt","shap_binary","shap_multiclass","shap_regression","shap_single_output"])
def test_normal_app_ml_actual_upload_formal_plan_model_metrics_and_persisted_explanation(engine,case):
    import io,hashlib,math
    import numpy as np
    import pandas as pd
    import sklearn.model_selection as selection
    import sklearn.ensemble as ensemble
    import sklearn.linear_model as linear_models
    from functools import wraps
    from copy import deepcopy
    from data_agent.tools import ml
    from data_agent.tools.registry import registry
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.facts import load_execution_plan
    from data_agent.session.history import list_artifacts
    from tests.support.rendered_text import table_rows,has_record,has_number,visible_text
    from tests.test_trusted_publication_runtime import _s3_distribution_id_save
    from tests.test_trusted_publication_native_families import _ml_frame
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine
    is_shap=case.startswith("shap_");classification=case.startswith("classification_") or case in {"shap_binary","shap_multiclass","shap_single_output"}
    trainer="classification" if classification else "regression_analysis"
    method=("auto" if case=="shap_single_output" else "rf") if is_shap else case.split("_",1)[1]
    kind="classification" if classification else "regression"
    frame=_ml_frame(classification,labels=(2,3,4) if case=="shap_multiclass" else (2,3))
    content=f"分析上传数据，将其命名为experiment，用{method}训练target的{kind}模型，报告实际随机留出指标"+("并报告当前模型各类及总体SHAP贡献，不能解释的保持未知。" if is_shap else "，不外推因果或时间表现。")
    scope={"datasets":["experiment"],"metrics":["target"]}
    specs=[{"kind":"fit","scope":dict(scope,parameters={"classification_method" if classification else "regression_method":method,"model_output":"metrics","cv_folds":0})}]
    train_args={"name":"experiment","target_col":"target","features":"x,z","method":method}
    if is_shap:
        specs.extend({"kind":"table","scope":dict(scope,parameters={"model_kind":kind,"shap_output":output})} for output in (["overall","per_class"] if classification else ["overall"]))
        script=_NativeProductModel(content,"experiment","shap_analysis",{"name":"experiment","target_col":"target","model_kind":kind},specs,[(trainer,train_args)],expected_result_available=case!='shap_single_output')
    else:script=_NativeProductModel(content,"experiment",trainer,train_args,specs,expected_result_available=case!='shap_single_output')
    auxiliary=_NativeProductModel(content,"experiment",script.tool,deepcopy(script.args),deepcopy(specs),deepcopy(script.preparatory_calls),expected_result_available=case!='shap_single_output')
    split_calls=[];prediction_calls=[];explanation_calls=[];explainer_constructors=[];observed_models={}
    original_c15_owner=ml._classification_training_origin
    trainer_func=registry.get(trainer).func;shap_func=registry.get("shap_analysis").func
    def checkpoint(stage,**extra):
        _s3_distribution_id_save("normal_ml_"+case+"_"+stage,dict(case=case,train_args=train_args,specs=specs,split_calls=split_calls,prediction_calls=prediction_calls,explainer_constructors=explainer_constructors,explanation_calls=explanation_calls,**extra))
    with pytest.MonkeyPatch.context() as observer_patch:
        original_split=selection.train_test_split
        @wraps(original_split)
        def observe_split(*arrays,**options):
            returned=original_split(*arrays,**options)
            split_calls.append(dict(inputs=[np.asarray(v).tolist() for v in arrays],options=deepcopy(options),outputs=[np.asarray(v).tolist() for v in returned]))
            return returned
        observer_patch.setattr(selection,"train_test_split",observe_split)
        estimator_class=({"auto":ensemble.GradientBoostingClassifier,"logistic":linear_models.LogisticRegression,"rf":ensemble.RandomForestClassifier} if classification else {"auto":ensemble.GradientBoostingRegressor,"linear":linear_models.ElasticNet,"rf":ensemble.RandomForestRegressor,"gbrt":ensemble.GradientBoostingRegressor})[method]
        original_predict=estimator_class.predict
        @wraps(original_predict)
        def observe_predict(self,*predict_args,**predict_options):
            returned=original_predict(self,*predict_args,**predict_options)
            observed_models[id(self)]=self
            values=predict_args[0] if predict_args else predict_options["X"]
            context=get_current_context()
            prediction_calls.append(dict(model_object_id=id(self),model_type=type(self).__name__,session_id=context.session_id if context is not None else None,input=np.asarray(values).tolist(),predictions=np.asarray(returned).tolist(),parameters=deepcopy(self.get_params(deep=False)),after_cache_write=any(v is self for v in ml._trained_models.values())))
            return returned
        observer_patch.setattr(estimator_class,"predict",observe_predict)
        if is_shap:
            import shap
            tree_class=shap.TreeExplainer;original_tree_init=tree_class.__init__;original_shap_values=tree_class.shap_values
            @wraps(original_tree_init)
            def observe_tree_init(self,model,*tree_args,**tree_options):
                returned=original_tree_init(self,model,*tree_args,**tree_options)
                explainer_constructors.append(dict(explainer_object_id=id(self),model_object_id=id(model),model_type=type(model).__name__))
                return returned
            @wraps(original_shap_values)
            def observe_shap_values(self,*value_args,**value_options):
                returned=original_shap_values(self,*value_args,**value_options)
                values=value_args[0] if value_args else value_options["X"]
                explanation_calls.append(dict(explainer_object_id=id(self),input=np.asarray(values).tolist(),columns=list(values.columns) if hasattr(values,"columns") else None,raw_kind="list" if isinstance(returned,list) else "array",raw_values=[np.asarray(v).tolist() for v in returned] if isinstance(returned,list) else np.asarray(returned).tolist()))
                return returned
            observer_patch.setattr(tree_class,"__init__",observe_tree_init)
            observer_patch.setattr(tree_class,"shap_values",observe_shap_values)
        manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:auxiliary)
        app=create_app();app.config["agent_manager"]=manager
        data=frame.to_csv(index=False).encode("utf-8");sid="s3_ml_"+case
        with app.test_client() as http:
            ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
            assert ticket["filename"]=="experiment.csv" and ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();script.ticket=ticket
            response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
            assert response.status_code==200
            events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
            checkpoint("http_returned",raw_hex=data.hex(),ticket=ticket,events=events,response_status=response.status_code,session_dir=str(cfg.sessions_resolved/sid))
            ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
            refreshed=http.get("/api/sessions/"+sid).get_json()
        saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
        checkpoint("saved",answer=answer,saved=saved,refreshed=refreshed)
        assert answer["body"]==saved["content"]==ends[0]["reply_content"]
        assert answer["requirement_outcomes"][0]["status"]==("partial" if case=="shap_single_output" else "answered"),answer["source_snapshot"]["requirements"]
        loop=manager.get(sid);receipts=loop.context.analysis_state.tool_receipts
        trained=next(r for r in receipts if r["tool_name"]==trainer)
        from data_agent.agent.publication.facts import load_receipt_result
        from data_agent.agent.context import use_agent_context
        with use_agent_context(loop.context):
            _,actual_training_receipt,raw,training_binding=load_receipt_result(session_id=sid,receipt_id=trained["id"])
        truth=raw["evaluation"]["y_true"];pred=raw["evaluation"]["y_pred"]
        if classification:
            assert raw["label_mapping"]==[{"encoded":i,"label":i+2} for i in range(3 if case=="shap_multiclass" else 2)]
            expected_accuracy=round(sum(t==p for t,p in zip(truth,pred))/len(truth),4)
            assert raw["metrics"]["accuracy"]==expected_accuracy
        else:
            n=len(truth);mean=sum(truth)/n;sse=sum((t-p)**2 for t,p in zip(truth,pred));sst=sum((t-mean)**2 for t in truth)
            assert raw["metrics"]=={"r2":round(1-sse/sst,4),"rmse":round(math.sqrt(sse/n),4),"mae":round(sum(abs(t-p) for t,p in zip(truth,pred))/n,4)}
        req=answer["source_snapshot"]["requirements"][0]
        claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
        metric=next(c for c in claims if c["basis_refs"][0]["result_path"]==["metrics"])
        assert metric["value"]==raw["metrics"] and metric["target"]["metric"]=="target"
        if is_shap:
            overall=next(c for c in claims if c["basis_refs"][0]["result_path"]==["shap_importance"])
            if case=="shap_single_output":assert overall["value"] is None and "未知" in answer["body"]
            else:
                assert {r["feature"] for r in overall["value"]}=={"x","z"}
                if classification:
                    by_class=next(c for c in claims if c["basis_refs"][0]["result_path"]==["per_class_importance"])
                    vectors=[{r["feature"]:r["mean_abs_shap"] for r in row["importance"]} for row in by_class["value"]]
                    assert [row["label"] for row in by_class["value"]]==([2,3,4] if case=="shap_multiclass" else [2,3])
                    assert all(abs(row["mean_abs_shap"]-sum(v[row["feature"]] for v in vectors)/len(vectors))<=1.000001e-6 for row in overall["value"])
        assert [name for name in script.calls if name!="tool_search"]==["start_analysis",trainer]+(["shap_analysis"] if is_shap else [])
        assert trained["step_id"].startswith("step_") and trained["required_delivery_ids"]
        assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
        with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
        assert exported["status"]=="exported"
        assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")

        assert loop.client is script and loop.auxiliary_llm_client is auxiliary and script is not auxiliary
        assert auxiliary.audit_requests and not script.audit_requests and len(auxiliary.audit_requests)==1
        assert not any(event=="error" for event,value in events) and answer["audit_status"]=="reviewed"
        assert saved["answer_ref"]["answer_id"]==answer["answer_id"]
        assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
        assert registry.get(trainer).func is trainer_func and registry.get("shap_analysis").func is shap_func and ml._classification_training_origin is original_c15_owner
        source_frame=pd.read_csv(io.BytesIO(data));source_X=source_frame[["x","z"]].to_numpy(dtype=float)
        labels=[2,3,4] if case=="shap_multiclass" else [2,3]
        source_y=np.asarray([labels.index(v) for v in source_frame["target"].tolist()]) if classification else source_frame["target"].to_numpy(dtype=float)
        permutation=np.random.RandomState(42).permutation(40);test_indices=permutation[:8];train_indices=permutation[8:]
        assert len(split_calls)==1 and split_calls[0]["options"]=={"test_size":.2,"random_state":42}
        split=split_calls[0]
        assert np.array_equal(np.asarray(split["inputs"][0]),source_X) and np.array_equal(np.asarray(split["inputs"][1]),source_y)
        for actual,expected in zip(split["outputs"],[source_X[train_indices],source_X[test_indices],source_y[train_indices],source_y[test_indices]]):assert np.array_equal(np.asarray(actual),expected)
        heldout=[record for record in prediction_calls if not record["after_cache_write"] and np.asarray(record["input"]).shape==source_X[test_indices].shape and np.array_equal(np.asarray(record["input"]),source_X[test_indices])]
        assert len(heldout)==1
        predicted=heldout[0];actual_model=observed_models[predicted["model_object_id"]]
        assert type(actual_model) is estimator_class and predicted["session_id"]==sid and predicted["parameters"]["random_state"]==42
        if method=="logistic":assert predicted["parameters"]["max_iter"]==1000
        if method in {"rf","gbrt","auto"}:assert predicted["parameters"]["n_estimators"]==100
        assert np.array_equal(np.asarray(predicted["input"]),source_X[test_indices])
        assert truth==source_y[test_indices].tolist() and pred==predicted["predictions"] and raw["method"]==estimator_class.__name__
        assert raw["requested_method"]==method and raw["feature_cols"]==["x","z"] and raw["train_size"]==32 and raw["test_size"]==8
        assert raw["validation"]=={"scheme":"random_holdout","random_state":42,"test_fraction":.2,"stratified":False,"split_unit":"row","time_aware":False,"source_rows":40,"effective_rows":40,"excluded_missing_rows":0} and "cv" not in raw
        expected_metrics={}
        if classification:
            matrix=[[sum(t==i and p==j for t,p in zip(truth,pred)) for j in range(len(labels))] for i in range(len(labels))]
            expected_classes=[];precisions=[];recalls=[];f1s=[]
            for i,label in enumerate(labels):
                support=sum(matrix[i]);positive=sum(row[i] for row in matrix);tp=matrix[i][i]
                precision=tp/positive if positive else 0.;recall=tp/support if support else 0.;f1=2*precision*recall/(precision+recall) if precision+recall else 0.
                precisions.append(precision);recalls.append(recall);f1s.append(f1)
                expected_classes.append(dict(encoded=i,label=label,precision=round(precision,4),recall=round(recall,4),f1=round(f1,4),support=support))
            expected_metrics=dict(accuracy=round(sum(t==p for t,p in zip(truth,pred))/8,4),f1_macro=round(sum(f1s)/len(labels),4),precision_macro=round(sum(precisions)/len(labels),4),recall_macro=round(sum(recalls)/len(labels),4))
            if len(labels)==2:expected_metrics.update(f1=round(f1s[1],4),precision=round(precisions[1],4),recall=round(recalls[1],4))
            assert raw["class_metrics"]==expected_classes and raw["confusion_matrix"]==matrix and raw["positive_class"]==(3 if len(labels)==2 else None)
            assert actual_model.classes_.tolist()==list(range(len(labels)))
        else:
            mean=sum(truth)/8;sse=sum((t-p)**2 for t,p in zip(truth,pred));sst=sum((t-mean)**2 for t in truth)
            expected_metrics=dict(r2=round(1-sse/sst,4),rmse=round(math.sqrt(sse/8),4),mae=round(sum(abs(t-p) for t,p in zip(truth,pred))/8,4))
        assert raw["metrics"]==expected_metrics
        keys=[key for key,value in ml._trained_models.items() if value is actual_model];assert len(keys)==1
        model_key=keys[0];metadata=ml._trained_model_metadata[model_key]
        assert metadata["_model_object"] is actual_model and metadata["kind"]==kind and metadata["target_col"]=="target" and metadata["feature_cols"]==["x","z"]
        assert metadata["data_identity"]==raw["data_identity"]==trained["data_identities"]["experiment"]==training_binding["data_identities"]["experiment"]
        assert actual_training_receipt==trained and trained["arguments"]==train_args
        assert any(origin.get("file_sha256")==ticket["sha256"] for origin in trained["data_identities"]["experiment"].get("source_origins",[]))
        if classification:
            assert metadata["label_mapping"]==raw["label_mapping"] and metadata["training_result_sha256"]==training_binding["result_sha256"]
            origin_checkpoint=metadata["_training_receipt_checkpoint"]
            assert origin_checkpoint["session_id"]==sid and isinstance(origin_checkpoint["receipt_ids"],tuple) and trained["id"] not in origin_checkpoint["receipt_ids"]
        # Regression deliberately does not demand classification-only origin/digest fields.
        metadata_observation={key:deepcopy(value) for key,value in metadata.items() if key!="_model_object"}
        metadata_observation["actual_cached_model_object_id"]=id(actual_model)
        training_detail=cfg.sessions_resolved/sid/trained["detail_ref"]["path"];training_bytes=training_detail.read_bytes()
        assert "sha256:"+hashlib.sha256(training_bytes).hexdigest()==trained["detail_ref"]["sha256"] and json.loads(training_bytes)==raw
        with use_agent_context(loop.context):training_plan=load_execution_plan(loop.context,trained)
        assert training_plan["id"]==trained["plan_id"] and training_plan["plan_sha256"]==trained["plan_sha256"]
        train_step=next(step for step in training_plan["method_plan"] if step["step_id"]==trained["step_id"])
        assert train_step["method"]==trainer and train_step["method_parameters"]==train_args
        assert trained["required_delivery_ids"]==[delivery["id"] for delivery in trained["execution_deliveries"]]==[delivery["id"] for delivery in train_step["required_deliveries"]]
        plan_originals=[]
        for artifact in list_artifacts(sid):
            reference=str(artifact.get("path","")).replace("\\","/");prefix="sessions/"+sid+"/"
            if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
            path=cfg.sessions_resolved/sid/reference[len(prefix):];plan_bytes=path.read_bytes();document=json.loads(plan_bytes)
            if document.get("id")==trained["plan_id"] and document.get("plan_sha256")==trained["plan_sha256"]:
                assert "sha256:"+hashlib.sha256(plan_bytes).hexdigest()==artifact["sha256"]
                plan_originals.append(dict(artifact=artifact,path=str(path),raw_sha256=hashlib.sha256(plan_bytes).hexdigest(),plan=document))
        assert plan_originals
        assert metric["basis_refs"][0]["receipt_id"]==trained["id"] and metric["basis_refs"][0]["data_identities"]==trained["data_identities"]
        metric_traces=[trace for trace in answer["render_trace"] if trace.get("kind")=="claim" and trace.get("ref")==metric["id"] and trace.get("disposition")=="accepted"];assert metric_traces
        for trace in metric_traces:
            text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
            for key,value in expected_metrics.items():assert has_number(text,key,value)
            assert all(limit in visible_text(text) for limit in raw["limitations"])
        shap_result=None;shap_receipt=None;shap_plan=None;expected_overall=None;expected_per_class=[];shap_traces=[]
        if is_shap:
            assert len(explainer_constructors)==len(explanation_calls)==1
            assert explainer_constructors[0]["model_object_id"]==id(actual_model) and explainer_constructors[0]["model_type"]==estimator_class.__name__
            explanation=explanation_calls[0]
            assert explanation["explainer_object_id"]==explainer_constructors[0]["explainer_object_id"] and explanation["columns"]==["x","z"]
            assert np.array_equal(np.asarray(explanation["input"]),source_X)
            arrays=[np.asarray(value) for value in explanation["raw_values"]] if explanation["raw_kind"]=="list" else None
            values=np.stack(arrays,axis=-1) if arrays is not None else np.asarray(explanation["raw_values"])
            assert values.shape[:2]==(40,2) and np.isfinite(values).all()
            def importance(weights):return [{"feature":f,"mean_abs_shap":round(float(weight),6)} for f,weight in sorted(zip(["x","z"],weights),key=lambda pair:-pair[1])]
            if not classification:
                assert values.ndim==2;expected_overall=importance(np.abs(values).mean(axis=0))
                aggregation="mean_abs_across_observations"
            elif case=="shap_single_output":
                assert values.ndim==2;expected_per_class=[{"label":3,"importance":importance(np.abs(values).mean(axis=0))}]
                aggregation="single_model_output"
            else:
                assert values.ndim==3 and values.shape[2]==len(labels)
                expected_per_class=[{"label":label,"importance":importance(np.abs(values[:,:,i]).mean(axis=0))} for i,label in enumerate(labels)]
                expected_overall=importance(np.abs(values).mean(axis=(0,2)));aggregation="equal_weight_mean_across_classes"
            shap_receipts=[receipt for receipt in receipts if receipt["tool_name"]=="shap_analysis"];assert len(shap_receipts)==1
            shap_receipt=shap_receipts[0]
            with use_agent_context(loop.context):
                _,_,shap_result,shap_binding=load_receipt_result(session_id=sid,receipt_id=shap_receipt["id"])
                shap_plan=load_execution_plan(loop.context,shap_receipt)
            shap_args={"name":"experiment","target_col":"target","model_kind":kind}
            assert shap_receipt["arguments"]==shap_args and shap_plan["plan_sha256"]==shap_receipt["plan_sha256"]
            shap_step=next(step for step in shap_plan["method_plan"] if step["step_id"]==shap_receipt["step_id"])
            assert shap_step["method"]=="shap_analysis" and shap_step["method_parameters"]==shap_args
            assert shap_receipt["required_delivery_ids"]==[d["id"] for d in shap_step["required_deliveries"]]
            assert shap_result["model_identity"]=={key:metadata.get(key) for key in ("model_key","kind","target_col","feature_cols","label_mapping")}
            assert shap_result["data_identity"]==metadata["data_identity"]==shap_binding["data_identities"]["experiment"]
            assert shap_result["model_type"]==estimator_class.__name__ and shap_result["n_observations"]==40 and shap_result["n_features"]==2
            assert shap_result["aggregation"]==aggregation and shap_result["shap_importance"]==expected_overall and shap_result["per_class_importance"]==expected_per_class
            assert shap_result["unexplained_classes"]==([2] if case=="shap_single_output" else [])
            if case=="shap_single_output":assert shap_result["status"]=="limited" and shap_result["reason_code"]=="unexplained_class_output"
            else:assert shap_result["status"]=="supported"
            for product in claims:
                basis=product["basis_refs"][0]
                if basis["receipt_id"]!=shap_receipt["id"] or basis["result_path"] not in (["shap_importance"],["per_class_importance"]):continue
                path=basis["result_path"][0]
                assert product["value"]==(expected_overall if path=="shap_importance" else expected_per_class) and basis["data_identities"]==shap_receipt["data_identities"]
                traces=[trace for trace in answer["render_trace"] if trace.get("kind")=="claim" and trace.get("ref")==product["id"] and trace.get("disposition")=="accepted"];assert traces
                for trace in traces:
                    text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
                    if path=="shap_importance":
                        if expected_overall is None:assert "\u672a\u77e5" in visible_text(text)
                        else:
                            shown=table_rows(text)[0];assert len(shown)==3
                            for row in expected_overall:assert has_record(text,row)
                    else:
                        shown=table_rows(text)[0]
                        assert [row[shown[0].index("label")] for row in shown[1:]]==[str(row["label"]) for row in expected_per_class]
                        for ordinal,row in enumerate(expected_per_class,1):
                            marker="\n\n\u7b2c "+str(ordinal)+" \u9879\n\n";assert text.count(marker)==1
                            section=text.split(marker,1)[1]
                            if ordinal<len(expected_per_class):section=section.split("\n\n\u7b2c "+str(ordinal+1)+" \u9879\n\n",1)[0]
                            nested=section.split("importance\n\n",1)[1];assert len(table_rows(nested)[0])==3
                            for feature in row["importance"]:assert has_record(nested,feature)
                    assert all(limit in visible_text(text) for limit in shap_result["limitations"])
                    shap_traces.append(dict(product_id=product["id"],path=path,trace=trace))
            assert any(record["path"]=="shap_importance" for record in shap_traces)
            if classification:assert any(record["path"]=="per_class_importance" for record in shap_traces)
        else:
            assert not explainer_constructors and not explanation_calls
        assert exported["format"]=="markdown"
        markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown_file.is_file()
        markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
        assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
        checkpoint("final",raw_hex=data.hex(),ticket=ticket,events=events,answer=answer,saved=saved,refreshed=refreshed,source_test_indices=test_indices.tolist(),source_train_indices=train_indices.tolist(),training_receipt=trained,training_binding=training_binding,training_result=raw,training_detail_path=str(training_detail),training_detail_sha256=hashlib.sha256(training_bytes).hexdigest(),training_plan=training_plan,plan_originals=plan_originals,actual_cached_model=metadata_observation,expected_metrics=expected_metrics,metric_traces=metric_traces,shap_receipt=shap_receipt,shap_result=shap_result,shap_plan=shap_plan,expected_shap_overall=expected_overall,expected_shap_per_class=expected_per_class,shap_traces=shap_traces,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=script is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,original_c15_owner_preserved=ml._classification_training_origin is original_c15_owner,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0)


@pytest.mark.parametrize("case",["features","clean","conversion","derive_field","write","edit","load_skill","unload_skill","enable_skill","disable_skill","delete_skill","optimize_good","optimize_not_found","transform_filter","transform_select","transform_rename","transform_sort","transform_group","transform_resample","transform_melt","transform_pivot"])
def test_normal_app_operation_or_allocation_actual_plan_sse_save_refresh_export(engine,case,tmp_path,monkeypatch):
    import io,hashlib
    import pandas as pd
    from tests.test_trusted_publication_native_families import _operation_spec
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;dataset="" if case in {"write","edit","load_skill","unload_skill","enable_skill","disable_skill","delete_skill"} else "experiment"
    if case.endswith("skill"):
        from data_agent.skills.loader import SkillLoader
        import data_agent.tools.skill_tools as skill_tools
        file=tmp_path/"isolated_skills/fixture/SKILL.md";file.parent.mkdir(parents=True)
        file.write_text("---\nname: fixture\nenabled: true\n---\nfixture instructions",encoding="utf-8")
        loader=SkillLoader(file.parent.parent);loader.discover();monkeypatch.setattr(skill_tools,"_loader",lambda:loader)
        if case in {"unload_skill","disable_skill","delete_skill"}:loader.load("fixture")
        if case=="enable_skill":loader.set_enabled("fixture",False)
    calls={"features":("derive_features",{"name":dataset,"feature_type":"lag_features","columns":"amount","save_as":"features"}),
        "clean":("clean_data",{"name":dataset,"deduplicate":True}),
        "conversion":("apply_type_conversion",{"name":dataset,"column":"amount","target_type":"numeric"}),
        "derive_field":("derive_field",{"name":dataset,"field_name":"double","expression":"amount * 2"}),
        "write":("write_file",{"path":"result.txt","content":"中文操作结果\n"}),
        "edit":("edit_file",{"path":"output/result.txt","old_text":"before","new_text":"after"}),
        "transform_filter":("transform_data",{"name":dataset,"operation":"filter","condition":"amount > 0"}),
        "transform_select":("transform_data",{"name":dataset,"operation":"select","columns":["amount"]}),
        "transform_rename":("transform_data",{"name":dataset,"operation":"rename","rename_mapping":{"amount":"value"}}),
        "transform_sort":("transform_data",{"name":dataset,"operation":"sort","sort_by":["group"],"ascending":False}),
        "transform_group":("transform_data",{"name":dataset,"operation":"group_aggregate","group_by":["group"],"aggregations":[{"column":"amount","functions":["sum"]}]}),
        "transform_resample":("transform_data",{"name":dataset,"operation":"resample","date_col":"day","freq":"W","resample_agg":{"amount":"sum"}}),
        "transform_melt":("transform_data",{"name":dataset,"operation":"pivot","melt_id_vars":["group"],"melt_value_vars":["amount"]}),
        "transform_pivot":("transform_data",{"name":dataset,"operation":"pivot","pivot_index":"group","pivot_columns":"day","pivot_values":"amount"})}
    if case.endswith("skill"):calls[case]=(case,{"name":"fixture"})
    if case.startswith("optimize"):
        tool="what_if_simulation";constraints='{"A":{"max":5}}' if case=="optimize_not_found" else '{}'
        args={"name":dataset,"mode":"optimize","target_metric":"amount","dimension":"group","goal_pct":100 if case=="optimize_not_found" else 10,"constraints":constraints}
        specs=[{"kind":"scenario","scope":{"datasets":[dataset],"metrics":["amount"],"parameters":{"simulation_mode":"optimize","goal_pct":args["goal_pct"],"allocation_constraints":json.loads(constraints)}}}]
    else:
        tool,args=calls[case];specs=[_operation_spec(tool,args,[dataset] if dataset else [])]
    content=("处理上传数据，将其命名为"+dataset+"；" if dataset else "")+"只完成指定操作或约束分配候选，不增加统计解释。"
    class AllocationReviewModel(_NativeProductModel):
        def observe_host_review(self, review):
            super().observe_host_review(review)
            part,=[p for p in review['parts'] if p.get('request_root')]
            if not case.startswith("optimize"):
                return
            assert part["text"] == content
            candidates = [c for c in review["claims"] if c.get("target", {}).get("tool") == "what_if_simulation"
                and c["target"].get("business_product", {}).get("kind") == "scenario"]
            assert len(candidates) == 1
            candidate = candidates[0]
            assert candidate["target"]["dataset"] == "experiment" and candidate["target"]["parameters"] == args
            assert candidate["target"]["business_product"]["parameters"] == {
                "simulation_mode": "optimize", "goal_pct": 100 if case == "optimize_not_found" else 10,
                "allocation_constraints": {"A": {"max": 5}} if case == "optimize_not_found" else {}}
            if case == "optimize_not_found":
                assert candidate["value"] is None
                assert candidate["target"]["completion_gap"]["status"] == "evidence_insufficient"
                assert "不证明数学不可行" in candidate["target"]["completion_gap"]["reason"]
            else:
                assert not candidate["target"].get("completion_gap")
                assert sum(row["required_change"] for row in candidate["value"]) == pytest.approx(20)

        def review_live(self,view):
            response=super().review_live(view)
            if case=='optimize_not_found':
                doc=json.loads(response.text)
                for row in doc['decisions'].values():row['reason']='本次约束分配未得到可核候选；缺少所请求结果，不证明数学不可行。'
                response.text=json.dumps(doc,ensure_ascii=False)
            return response

    model=AllocationReviewModel(content,dataset,tool,args,specs,
        expected_result_available=(case != "optimize_not_found") if case.startswith("optimize") else None)
    if case.startswith("optimize"):
        from copy import deepcopy
        auxiliary=AllocationReviewModel(content,dataset,tool,deepcopy(args),deepcopy(specs),expected_result_available=case!="optimize_not_found")
        manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    else:
        manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_effect_app_"+case
    if case=="edit":
        file=cfg.sessions_resolved/sid/"output/result.txt";file.parent.mkdir(parents=True);file.write_text("before",encoding="utf-8")
    data=pd.DataFrame({"group":["A","B"],"amount":[100.,100.],"day":["2026-10-01","2026-10-02"]}).to_csv(index=False).encode("utf-8")
    with app.test_client() as http, observe_review(auxiliary if case.startswith("optimize") else model):
        uploads=[]
        if dataset:
            ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
            assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket;uploads=[ticket]
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":uploads})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case=="optimize_not_found" else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0]
    if case.startswith("optimize"):
        c=next(c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim'))
        assert not auxiliary.review_failures, auxiliary.review_failures
        assert answer["audit_status"] == "reviewed" and len(auxiliary.audit_requests) == 1
        if case=="optimize_not_found":
            assert c["value"] is None and c["target"]["completion_gap"]["status"] == "evidence_insufficient"
            assert "不证明数学不可行" in answer["body"]
            coverage = [t for t in answer["render_trace"] if t["kind"] == "request"]
            assert len(coverage) == 1 and coverage[0]["disposition"] == "reject"
            missing=coverage[0]['obligation_checks']
            assert missing and all(c['outcome']=='missing' and c['support_refs']==[] for c in missing)
            cursor=0
            for check in sorted(missing,key=lambda c:c['source']['start']):
                assert check['source']['start']==cursor
                cursor=check['source']['end']
            assert cursor==len(content)  # No part of the original allocation request is silently dropped.
        else:assert sum(r["required_change"] for r in c["value"])==pytest.approx(20)
    else:
        assert published_refs(answer,'effect') and not req["claim_ids"]
        effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
        assert effect["action"]==tool and effect["session_id"]==sid and "操作完成" in answer["body"]
        if case=="write":assert (cfg.sessions_resolved/sid/"output/result.txt").read_text(encoding="utf-8")==args["content"]
        elif case=="edit":assert (cfg.sessions_resolved/sid/"output/result.txt").read_text(encoding="utf-8")=="after"
        elif case.endswith("skill"):
            assert effect["object"]["kind"]=="skill" and not effect["data_identities"]
        else:assert effect["object"]["identity"]["parent_version_ids"]==[effect["before"]["source_data_identities"][dataset]["version_id"]]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    if case.startswith("optimize"):
        from data_agent.agent.context import use_agent_context
        with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer["body"],"md")
    else:
        exported=export_assistant_reply(sid,answer["body"],"md")
        assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]==tool)
    if case == "optimize_not_found":
        # The observer checks the original result bytes; the reviewer above gets only its public request.
        original = (cfg.sessions_resolved / sid / receipt["detail_ref"]["path"]).read_bytes()
        assert "sha256:" + hashlib.sha256(original).hexdigest() == receipt["detail_ref"]["sha256"]
        result = json.loads(original)
        assert result["status"] == "candidate_not_found"
        assert result["baseline"] == 200 and result["target"] == 400 and result["gap"] == 200
        assert result["projected"] is None and result["actual_pct"] is None and result["breakdown"] == []
        assert result["constraints"] == {"A": {"max": 5}} and result["default_bounds"] == {"min": -100, "max": 100}
    from data_agent.agent.publication.native import direct_operation
    assert receipt['required_delivery_ids']==[d['id'] for d in receipt['execution_deliveries']]
    assert receipt['required_delivery_ids'] and receipt['request_requirement_id'] in receipt['requirement_ids']
    if direct_operation(tool,args):
        assert not receipt['plan_id'] and not receipt['step_id'] and receipt['operation_binding']['session_id']==sid
    else:
        assert receipt['plan_id'] and receipt['step_id'].startswith('step_')

    if case.startswith("optimize"):
        from copy import deepcopy
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.facts import load_receipt_result,load_execution_plan
        from data_agent.session.history import list_artifacts
        from tests.support.rendered_text import has_number,has_record,has_pair,visible_text,table_rows
        plan_originals=[]
        def inspect_receipt(actual_receipt):
            loop=manager.get(sid)
            with use_agent_context(loop.context):
                _,loaded,result,binding=load_receipt_result(session_id=sid,receipt_id=actual_receipt["id"])
                plan=load_execution_plan(loop.context,actual_receipt)
            assert loaded==actual_receipt and plan["id"]==actual_receipt["plan_id"] and plan["plan_sha256"]==actual_receipt["plan_sha256"]
            step=next(s for s in plan["method_plan"] if s["step_id"]==actual_receipt["step_id"])
            assert step["method"]==actual_receipt["tool_name"] and step["method_parameters"]==actual_receipt["arguments"]
            def execution_payload(document):
                payload=deepcopy(document)
                for key in ("id","created_at","review_status","plan_sha256","requirement_revision"):payload.pop(key,None)
                for actual_step in payload["method_plan"]:actual_step.pop("plan_id",None)
                return payload
            expected_payload=execution_payload(plan)
            expected_digest="sha256:"+hashlib.sha256(json.dumps(expected_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()
            assert expected_digest==plan["plan_sha256"]==actual_receipt["plan_sha256"]
            matched=[];prefix="sessions/"+sid+"/"
            with use_agent_context(loop.context):artifacts=list_artifacts(sid)
            for artifact in artifacts:
                reference=str(artifact.get("path","")).replace("\\","/")
                if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
                path=cfg.sessions_resolved/sid/reference[len(prefix):];raw_bytes=path.read_bytes();candidate=json.loads(raw_bytes)
                if candidate.get("id")!=actual_receipt["plan_id"] or candidate.get("plan_sha256")!=actual_receipt["plan_sha256"]:continue
                assert "sha256:"+hashlib.sha256(raw_bytes).hexdigest()==artifact["sha256"]
                actual_payload=execution_payload(candidate)
                assert actual_payload==expected_payload
                assert "sha256:"+hashlib.sha256(json.dumps(actual_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()==candidate["plan_sha256"]==actual_receipt["plan_sha256"]
                matched.append(dict(artifact=artifact,path=str(path),bytes_hex=raw_bytes.hex(),raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),plan=candidate))
            assert matched;plan_originals.extend(matched)
            detail=cfg.sessions_resolved/sid/actual_receipt["detail_ref"]["path"];detail_bytes=detail.read_bytes()
            assert "sha256:"+hashlib.sha256(detail_bytes).hexdigest()==actual_receipt["detail_ref"]["sha256"] and json.loads(detail_bytes)==result
            identity=actual_receipt["data_identities"]["experiment"]
            assert binding["data_identities"]["experiment"]==identity
            assert any(origin.get("file_sha256")==ticket["sha256"] and origin.get("session_id")==sid for origin in identity.get("source_origins",[]))
            return result,binding,plan,dict(path=str(detail),raw_sha256=hashlib.sha256(detail_bytes).hexdigest(),bytes_hex=detail_bytes.hex())
        def inspect_product(claim,path,expected,result_receipt):
            basis=claim["basis_refs"][0]
            assert basis["receipt_id"]==result_receipt["id"] and basis["result_path"]==[path] and basis["data_identities"]==result_receipt["data_identities"]
            assert claim["target"]["dataset"]=="experiment" and claim["target"]["parameters"]==result_receipt["arguments"]
            assert claim["value"]==expected and claim["id"] in set(req.get("claim_ids",[]))|set(req.get("product_claim_ids",[]))
            traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
            assert traces
            for trace in traces:
                text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
                if isinstance(expected,list):
                    assert len(table_rows(text)[0])==len(expected)+1
                    for row in expected:assert has_record(text,row)
                elif isinstance(expected,dict):
                    for label,value in expected.items():
                        if value is None:assert has_pair(text,label,"未知")
                        elif type(value) in {float,int}:assert has_number(text,label,value)
                elif expected is None:assert "未知" in visible_text(text)
                else:assert has_number(text,path,expected)
            return dict(product_id=claim["id"],path=path,traces=traces)
        raw,binding,plan,detail=inspect_receipt(receipt)
        _s3_distribution_id_save("simulation_allocation_"+case+"_raw",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,receipt=receipt,raw=raw,binding=binding,plan=plan,detail=detail,plan_originals=plan_originals,answer=answer,saved=saved,refreshed=refreshed))
        assert receipt["arguments"]==args and raw["method"]=="share_allocation_sequential_clipping"
        source=pd.read_csv(io.BytesIO(data));assert source["group"].tolist()==["A","B"] and source["amount"].tolist()==[100.,100.]
        assert raw["basis_by_dimension"]=={"A":100.,"B":100.} and raw["baseline"]==200 and raw["default_bounds"]=={"min":-100,"max":100}
        assert raw["goal_pct"]==args["goal_pct"] and raw["constraints"]==json.loads(args["constraints"])
        assert raw["target"]==pytest.approx(200*(1+args["goal_pct"]/100)) and raw["gap"]==pytest.approx(raw["target"]-200)
        if case=="optimize_good":
            assert raw["status"]=="candidate_verified" and raw["projected"]==pytest.approx(220) and raw["actual_pct"]==pytest.approx(10)
            assert raw["verification"]=={"all_bounds_satisfied":True,"target_satisfied":True}
            expected_rows=[dict(dimension_value=group,current=100.,required_change=10.,required_pct=10.,min_pct=-100,max_pct=100,constrained=False) for group in ["A","B"]]
            assert len(raw["breakdown"])==2 and {r["dimension_value"] for r in raw["breakdown"]}=={"A","B"}
            for actual in raw["breakdown"]:
                expected=next(r for r in expected_rows if r["dimension_value"]==actual["dimension_value"])
                for key,value in expected.items():assert actual[key]==(pytest.approx(value) if type(value) in {int,float} else value)
            visible_product=inspect_product(c,"breakdown",raw["breakdown"],receipt)
        else:
            assert raw["status"]=="candidate_not_found" and raw["projected"] is None and raw["actual_pct"] is None and raw["breakdown"]==[]
            assert c["value"] is None and c["target"]["completion_gap"]["status"]=="evidence_insufficient"
            assert c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"]
            traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==c["id"] and t.get("disposition")=="accepted"];assert traces
            for trace in traces:assert answer["body"][trace["start"]:trace["end"]]==trace["rendered_text"] and req["id"] in trace["requirement_ids"] and "未知" in visible_text(trace["rendered_text"])
            visible_product=dict(product_id=c["id"],traces=traces)
        assert response.status_code==200 and not any(e=="error" for e,d in events)
        assert model is not auxiliary and manager.get(sid).client is model and manager.get(sid).auxiliary_llm_client is auxiliary
        assert answer["audit_status"]=="reviewed" and len(auxiliary.audit_requests)==1 and not model.audit_requests
        assert any(m.get("answer_ref")==saved["answer_ref"] and m.get("content")==answer["body"] for m in refreshed["messages"])
        answer_bytes=(cfg.sessions_resolved/sid/saved["answer_ref"]["path"]).read_bytes()
        assert "sha256:"+hashlib.sha256(answer_bytes).hexdigest()==saved["answer_ref"]["sha256"] and json.loads(answer_bytes)==answer
        assert "sha256:"+hashlib.sha256(answer["body"].encode("utf-8")).hexdigest()==answer["content_sha256"]==saved["answer_sha256"]
        assert exported["status"]=="exported" and exported["format"]=="markdown"
        markdown=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown.is_file()
        markdown_bytes=markdown.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
        assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
        _s3_distribution_id_save("simulation_allocation_"+case+"_complete",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,receipt=receipt,raw=raw,binding=binding,plan=plan,detail=detail,plan_originals=plan_originals,visible_product=visible_product,answer=answer,saved=saved,refreshed=refreshed,md=exported,markdown_path=str(markdown),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,provider_calls=0,session_dir=str(cfg.sessions_resolved/sid)))


def test_normal_app_skill_session_loading_global_admin_and_visible_effects(engine,tmp_path,monkeypatch):
    import data_agent.agent.loop as module
    import data_agent.config_resolver as resolver
    from data_agent.skills.loader import SkillLoader
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.session.history import load_session
    from tests.test_trusted_publication_native_families import _operation_spec
    file=tmp_path/"session_skills/fixture/SKILL.md";file.parent.mkdir(parents=True)
    file.write_text("---\nname: fixture\nenabled: true\n---\nPRIVATE_SESSION_INSTRUCTION",encoding="utf-8")
    owner=SkillLoader(file.parent.parent);owner.discover();monkeypatch.setattr(module,"_skill_loader",owner)
    monkeypatch.setattr(resolver,"resolve_skills_dirs",lambda:[file.parent.parent])
    class Observe(_NativeProductModel):
        def __init__(self,*a):super().__init__(*a);self.systems=[]
        def chat(self,*a,**kw):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):return super().chat(*a,**kw)
            self.systems.append(kw.get("system",""));return super().chat(*a,**kw)
    specs=[("load_skill",{"name":"fixture"}),("write_file",{"path":"separate.txt","content":"session B"})]
    models=[Observe("只完成指定操作", "",tool,args,[_operation_spec(tool,args)]) for tool,args in specs]
    pending=iter(models);current=[]
    def factory(**kw):current[:]=[next(pending)];return current[0]
    manager=AgentManager(client_factory=factory,auxiliary_client_factory=lambda:current[0])
    app=create_app();app.config["agent_manager"]=manager
    with app.test_client() as http:
        for sid in ("skill_app_a","skill_app_b"):
            response=http.post("/api/chat",json={"session_id":sid,"message":"只完成指定操作"})
            events=[json.loads(b.split("\ndata: ",1)[1]) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event: turn_end")]
            assert len(events)==1 and events[0]["status"]=="completed"
            saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
            assert answer["requirement_outcomes"][0]["status"]=="answered" and answer["body"]==events[0]["reply_content"]
            assert any(m.get("answer_ref")==saved["answer_ref"] for m in http.get("/api/sessions/"+sid).get_json()["messages"])
        assert any("PRIVATE_SESSION_INSTRUCTION" in s for s in models[0].systems)
        assert all("PRIVATE_SESSION_INSTRUCTION" not in s for s in models[1].systems)
        assert manager.get("skill_app_a")._skill_loader.list_loaded()
        assert not manager.get("skill_app_b")._skill_loader.list_loaded()
        http.post("/api/skills/fixture/disable")
        assert not manager.get("skill_app_a")._skill_loader.list_loaded()
        assert not manager.get("skill_app_a")._skill_loader.get_prompt_injections()


@pytest.mark.parametrize("case",["eleven","numeric","reverse","zero_reverse"])
def test_normal_app_sensitivity_actual_upload_plan_visible_unknown_and_export(engine,case):
    import io,hashlib,pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from copy import deepcopy
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_plan
    from data_agent.session.history import list_artifacts
    from tests.support.rendered_text import has_number,has_record,has_pair,visible_text,table_rows
    _,cfg=engine
    plan_originals=[]
    def inspect_receipt(actual_receipt):
        loop=manager.get(sid)
        with use_agent_context(loop.context):
            _,loaded,result,binding=load_receipt_result(session_id=sid,receipt_id=actual_receipt["id"])
            plan=load_execution_plan(loop.context,actual_receipt)
        assert loaded==actual_receipt and plan["id"]==actual_receipt["plan_id"] and plan["plan_sha256"]==actual_receipt["plan_sha256"]
        step=next(s for s in plan["method_plan"] if s["step_id"]==actual_receipt["step_id"])
        assert step["method"]==actual_receipt["tool_name"] and step["method_parameters"]==actual_receipt["arguments"]
        def execution_payload(document):
            payload=deepcopy(document)
            for key in ("id","created_at","review_status","plan_sha256","requirement_revision"):payload.pop(key,None)
            for actual_step in payload["method_plan"]:actual_step.pop("plan_id",None)
            return payload
        expected_payload=execution_payload(plan)
        expected_digest="sha256:"+hashlib.sha256(json.dumps(expected_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()
        assert expected_digest==plan["plan_sha256"]==actual_receipt["plan_sha256"]
        matched=[];prefix="sessions/"+sid+"/"
        with use_agent_context(loop.context):artifacts=list_artifacts(sid)
        for artifact in artifacts:
            reference=str(artifact.get("path","")).replace("\\","/")
            if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
            path=cfg.sessions_resolved/sid/reference[len(prefix):];raw_bytes=path.read_bytes();candidate=json.loads(raw_bytes)
            if candidate.get("id")!=actual_receipt["plan_id"] or candidate.get("plan_sha256")!=actual_receipt["plan_sha256"]:continue
            assert "sha256:"+hashlib.sha256(raw_bytes).hexdigest()==artifact["sha256"]
            actual_payload=execution_payload(candidate)
            assert actual_payload==expected_payload
            assert "sha256:"+hashlib.sha256(json.dumps(actual_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()==candidate["plan_sha256"]==actual_receipt["plan_sha256"]
            matched.append(dict(artifact=artifact,path=str(path),bytes_hex=raw_bytes.hex(),raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),plan=candidate))
        assert matched;plan_originals.extend(matched)
        detail=cfg.sessions_resolved/sid/actual_receipt["detail_ref"]["path"];detail_bytes=detail.read_bytes()
        assert "sha256:"+hashlib.sha256(detail_bytes).hexdigest()==actual_receipt["detail_ref"]["sha256"] and json.loads(detail_bytes)==result
        identity=actual_receipt["data_identities"]["experiment"]
        assert binding["data_identities"]["experiment"]==identity
        assert any(origin.get("file_sha256")==ticket["sha256"] and origin.get("session_id")==sid for origin in identity.get("source_origins",[]))
        return result,binding,plan,dict(path=str(detail),raw_sha256=hashlib.sha256(detail_bytes).hexdigest(),bytes_hex=detail_bytes.hex())
    def inspect_product(claim,path,expected,result_receipt):
        basis=claim["basis_refs"][0]
        assert basis["receipt_id"]==result_receipt["id"] and basis["result_path"]==[path] and basis["data_identities"]==result_receipt["data_identities"]
        assert claim["target"]["dataset"]=="experiment" and claim["target"]["parameters"]==result_receipt["arguments"]
        assert claim["value"]==expected and claim["id"] in set(req.get("claim_ids",[]))|set(req.get("product_claim_ids",[]))
        traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
        assert traces
        for trace in traces:
            text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
            if isinstance(expected,list):
                assert len(table_rows(text)[0])==len(expected)+1
                for row in expected:assert has_record(text,row)
            elif isinstance(expected,dict):
                for label,value in expected.items():
                    if value is None:assert has_pair(text,label,"未知")
                    elif type(value) in {float,int}:assert has_number(text,label,value)
            elif expected is None:assert "未知" in visible_text(text)
            else:assert has_number(text,path,expected)
        return dict(product_id=claim["id"],path=path,traces=traces)
    frame=pd.DataFrame({"group":["A","B"],"amount":[100.,200.]})
    args={"name":"experiment","mode":"sensitivity","metric":"amount","dimension":"group"}
    params={"simulation_dimension":"group"}
    reverse=case in {"reverse","zero_reverse"}
    if reverse:
        if case=="zero_reverse":frame["amount"]=[100.,-100.]
        args["target_value"]="100" if case=="zero_reverse" else "600"
        params.update(simulation_mode="sensitivity_reverse",simulation_target=float(args["target_value"]))
    else:
        if case=="eleven":frame=pd.DataFrame({"group":[str(i) for i in range(11)],"amount":[100.]*11})
        if case=="numeric":frame["group"]=[1,2];args["dim_value"]="1";params["simulation_dimension_value"]="1"
        args["change_pct"]=10;params.update(simulation_mode="sensitivity",simulation_change_pct=10)
    outputs=["baseline_total" if reverse else "baseline","breakdown"]
    specs=[{"kind":"scenario","scope":{"datasets":["experiment"],"metrics":["amount"],"parameters":dict(params,simulation_output=output)}} for output in outputs]
    content="处理上传数据，将其命名为experiment；按指定敏感性算术情景保留基线与全部分组，不能反推的结果显示未知。"
    model=_NativeProductModel(content,"experiment","what_if_simulation",args,specs,expected_result_available=case!='zero_reverse')
    auxiliary=_NativeProductModel(content,"experiment","what_if_simulation",deepcopy(args),deepcopy(specs),expected_result_available=case!='zero_reverse')
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_sensitivity_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        _s3_distribution_id_save("simulation_sensitivity_"+case+"_http",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,response_status=response.status_code,session_dir=str(cfg.sessions_resolved/sid)))
        ends=[json.loads(b.split("\ndata: ",1)[1]) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event: turn_end")]
        assert len(ends)==1 and ends[0]["status"]=="completed"
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case=="zero_reverse" else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0]
    claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    rows=next(c["value"] for c in claims if c["basis_refs"][0]["result_path"]==["breakdown"])
    assert len(rows)==len(frame)
    if case=="zero_reverse":assert all(r["required_change"] is None for r in rows) and "未知" in answer["body"]
    elif reverse:assert sum(r["required_change"] for r in rows)==pytest.approx(300)
    elif case=="numeric":assert sum(r["change"] for r in rows)==pytest.approx(10)
    else:assert sum(r["change"] for r in rows)==pytest.approx(110)
    assert [name for name in model.calls if name!="tool_search"]==["start_analysis","what_if_simulation"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")

    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="what_if_simulation")
    raw,binding,plan,detail=inspect_receipt(receipt)
    _s3_distribution_id_save("simulation_sensitivity_"+case+"_raw",dict(receipt=receipt,raw=raw,binding=binding,plan_originals=plan_originals,detail=detail,answer=answer,saved=saved,refreshed=refreshed))
    assert receipt["arguments"]==args and raw["scenario_parameters"]==params and raw["claim_ceiling"]=="arithmetic_scenario"
    source=pd.read_csv(io.BytesIO(data));basis={str(row.group):float(row.amount) for row in source.itertuples(index=False)}
    assert raw["basis_by_dimension"]==basis
    if case=="eleven":assert len(basis)==11 and set(basis)=={str(i) for i in range(11)}
    if case=="numeric":assert basis=={"1":100.,"2":200.} and args["dim_value"]=="1"
    total=sum(basis.values());expected_rows=[]
    if reverse:
        target=float(args["target_value"]);gap=target-total;unknown=total==0 and gap!=0
        for group,value in basis.items():
            change=None if unknown else gap*value/total
            expected_rows.append(dict(dimension_value=group,current=value,required_change=change,required_pct=None if change is None else change/value*100))
        assert raw["baseline_total"]==total and raw["target"]==target and raw["gap"]==gap
        assert raw["required_total_pct"]==(None if unknown else gap/total*100) and raw["status"]==("limited" if unknown else "arithmetic_complete")
    else:
        for group,value in basis.items():
            projected=value*(1+args["change_pct"]/100) if not args.get("dim_value") or group==args["dim_value"] else value
            expected_rows.append(dict(dimension_value=group,baseline=value,projected=projected,change=projected-value))
        projected=sum(row["projected"] for row in expected_rows);impact=projected-total
        assert raw["baseline"]["total"]==pytest.approx(total) and raw["projected"]["total"]==pytest.approx(projected)
        assert raw["impact"]["absolute"]==pytest.approx(impact) and raw["impact"]["relative_pct"]==pytest.approx(impact/total*100)
    assert len(raw["breakdown"])==len(expected_rows)
    actual_rows={row["dimension_value"]:row for row in raw["breakdown"]};assert set(actual_rows)==set(basis)
    for expected in expected_rows:
        actual=actual_rows[expected["dimension_value"]]
        assert set(actual)==set(expected)
        for key,value in expected.items():
            assert actual[key]==(pytest.approx(value) if type(value) in {int,float} else value)
    visible_products=[]
    for path in (["baseline_total","target","gap","required_total_pct","breakdown"] if reverse else ["baseline","projected","impact","breakdown"]):
        product=next(c for c in claims if c["basis_refs"][0]["result_path"]==[path])
        visible_products.append(inspect_product(product,path,raw[path],receipt))
    if case=="zero_reverse":
        assert req["gap"] is None and raw["required_total_pct"] is None
        products_by_path={c["basis_refs"][0]["result_path"][0]:c for c in claims}
        assert all(products_by_path[path]["target"]["completion_gap"]["status"]=="evidence_insufficient" for path in ("breakdown","required_total_pct"))
        assert all(not products_by_path[path]["target"].get("completion_gap") for path in ("baseline_total","target","gap"))
        coverage=[trace for trace in answer["render_trace"] if trace["kind"]=="request" and req["id"] in trace["requirement_ids"]]
        assert len(coverage)==1 and coverage[0]["disposition"]=="reject"
        assert [(check["kind"],check["outcome"],check["support_refs"]) for check in coverage[0]["obligation_checks"]]==[("result","missing",[])]
    else:assert req["gap"] is None
    assert response.status_code==200 and not any(e=="error" for e,d in events)
    assert model is not auxiliary and manager.get(sid).client is model and manager.get(sid).auxiliary_llm_client is auxiliary
    assert answer["audit_status"]=="reviewed" and len(auxiliary.audit_requests)==1 and not model.audit_requests
    assert any(m.get("answer_ref")==saved["answer_ref"] and m.get("content")==answer["body"] for m in refreshed["messages"])
    answer_bytes=(cfg.sessions_resolved/sid/saved["answer_ref"]["path"]).read_bytes()
    assert "sha256:"+hashlib.sha256(answer_bytes).hexdigest()==saved["answer_ref"]["sha256"] and json.loads(answer_bytes)==answer
    assert "sha256:"+hashlib.sha256(answer["body"].encode("utf-8")).hexdigest()==answer["content_sha256"]==saved["answer_sha256"]
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown.is_file()
    markdown_bytes=markdown.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    _s3_distribution_id_save("simulation_sensitivity_"+case+"_complete",dict(args=args,raw_hex=data.hex(),ticket=ticket,events=events,receipt=receipt,raw=raw,binding=binding,plan_originals=plan_originals,detail=detail,independent_basis=basis,expected_rows=expected_rows,visible_products=visible_products,answer=answer,saved=saved,refreshed=refreshed,md=exported,markdown_path=str(markdown),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,provider_calls=0,session_dir=str(cfg.sessions_resolved/sid)))


def test_normal_app_model_scenario_reuses_actual_trained_model_and_persists(engine):
    import io,hashlib
    import pandas as pd
    from tests.test_trusted_publication_native_families import _ml_frame
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from copy import deepcopy
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_plan
    from data_agent.session.history import list_artifacts
    from tests.support.rendered_text import has_number,has_record,has_pair,visible_text,table_rows
    import numpy as np
    from functools import wraps
    from sklearn.ensemble import RandomForestRegressor
    from data_agent.tools import ml
    from data_agent.tools.registry import registry
    from data_agent.agent.context import get_current_context
    _,cfg=engine
    plan_originals=[]
    def inspect_receipt(actual_receipt):
        loop=manager.get(sid)
        with use_agent_context(loop.context):
            _,loaded,result,binding=load_receipt_result(session_id=sid,receipt_id=actual_receipt["id"])
            plan=load_execution_plan(loop.context,actual_receipt)
        assert loaded==actual_receipt and plan["id"]==actual_receipt["plan_id"] and plan["plan_sha256"]==actual_receipt["plan_sha256"]
        step=next(s for s in plan["method_plan"] if s["step_id"]==actual_receipt["step_id"])
        assert step["method"]==actual_receipt["tool_name"] and step["method_parameters"]==actual_receipt["arguments"]
        def execution_payload(document):
            payload=deepcopy(document)
            for key in ("id","created_at","review_status","plan_sha256","requirement_revision"):payload.pop(key,None)
            for actual_step in payload["method_plan"]:actual_step.pop("plan_id",None)
            return payload
        expected_payload=execution_payload(plan)
        expected_digest="sha256:"+hashlib.sha256(json.dumps(expected_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()
        assert expected_digest==plan["plan_sha256"]==actual_receipt["plan_sha256"]
        matched=[];prefix="sessions/"+sid+"/"
        with use_agent_context(loop.context):artifacts=list_artifacts(sid)
        for artifact in artifacts:
            reference=str(artifact.get("path","")).replace("\\","/")
            if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
            path=cfg.sessions_resolved/sid/reference[len(prefix):];raw_bytes=path.read_bytes();candidate=json.loads(raw_bytes)
            if candidate.get("id")!=actual_receipt["plan_id"] or candidate.get("plan_sha256")!=actual_receipt["plan_sha256"]:continue
            assert "sha256:"+hashlib.sha256(raw_bytes).hexdigest()==artifact["sha256"]
            actual_payload=execution_payload(candidate)
            assert actual_payload==expected_payload
            assert "sha256:"+hashlib.sha256(json.dumps(actual_payload,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()==candidate["plan_sha256"]==actual_receipt["plan_sha256"]
            matched.append(dict(artifact=artifact,path=str(path),bytes_hex=raw_bytes.hex(),raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),plan=candidate))
        assert matched;plan_originals.extend(matched)
        detail=cfg.sessions_resolved/sid/actual_receipt["detail_ref"]["path"];detail_bytes=detail.read_bytes()
        assert "sha256:"+hashlib.sha256(detail_bytes).hexdigest()==actual_receipt["detail_ref"]["sha256"] and json.loads(detail_bytes)==result
        identity=actual_receipt["data_identities"]["experiment"]
        assert binding["data_identities"]["experiment"]==identity
        assert any(origin.get("file_sha256")==ticket["sha256"] and origin.get("session_id")==sid for origin in identity.get("source_origins",[]))
        return result,binding,plan,dict(path=str(detail),raw_sha256=hashlib.sha256(detail_bytes).hexdigest(),bytes_hex=detail_bytes.hex())
    def inspect_product(claim,path,expected,result_receipt):
        basis=claim["basis_refs"][0]
        assert basis["receipt_id"]==result_receipt["id"] and basis["result_path"]==[path] and basis["data_identities"]==result_receipt["data_identities"]
        assert claim["target"]["dataset"]=="experiment" and claim["target"]["parameters"]==result_receipt["arguments"]
        assert claim["value"]==expected and claim["id"] in set(req.get("claim_ids",[]))|set(req.get("product_claim_ids",[]))
        traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
        assert traces
        for trace in traces:
            text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and req["id"] in trace["requirement_ids"]
            if isinstance(expected,list):
                assert len(table_rows(text)[0])==len(expected)+1
                for row in expected:assert has_record(text,row)
            elif isinstance(expected,dict):
                for label,value in expected.items():
                    if value is None:assert has_pair(text,label,"未知")
                    elif type(value) in {float,int}:assert has_number(text,label,value)
            elif expected is None:assert "未知" in visible_text(text)
            else:assert has_number(text,path,expected)
        return dict(product_id=claim["id"],path=path,traces=traces)
    content="处理上传数据，将其命名为experiment；先训练当前回归模型，再给x加10%的模型情景均值和差值，不作因果推断。"
    specs=[{"kind":"scenario","scope":{"datasets":["experiment"],"metrics":["target"],"parameters":{"simulation_mode":"predict","simulation_feature_changes":{"x":10},"simulation_output":output}}} for output in ("baseline","projected","impact")]
    train=("regression_analysis",{"name":"experiment","target_col":"target","features":"x,z","method":"rf"})
    model=_NativeProductModel(content,"experiment","what_if_simulation",{"name":"experiment","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"},specs,preparatory_calls=[train])
    auxiliary=_NativeProductModel(content,"experiment","what_if_simulation",{"name":"experiment","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"},deepcopy(specs),preparatory_calls=deepcopy([train]))
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_model_scenario"
    data=_ml_frame(False).to_csv(index=False).encode("utf-8")
    predict_calls=[];observed_models={};original_predict=RandomForestRegressor.predict
    original_train=registry.get("regression_analysis").func;original_scenario=registry.get("what_if_simulation").func;original_c15_owner=ml._classification_training_origin
    @wraps(original_predict)
    def observe_predict(self,*args,**kwargs):
        returned=original_predict(self,*args,**kwargs);context=get_current_context();x=args[0] if args else kwargs["X"]
        observed_models[id(self)]=self
        predict_calls.append(dict(model_id=id(self),model_type=type(self).__name__,parameters=deepcopy(self.get_params(deep=False)),session_id=context.session_id if context is not None else None,input=np.asarray(x).tolist(),predictions=np.asarray(returned).tolist()))
        return returned
    with pytest.MonkeyPatch.context() as spy:
        spy.setattr(RandomForestRegressor,"predict",observe_predict)
        with app.test_client() as http:
            ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
            assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
            response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
            events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
            _s3_distribution_id_save("simulation_model_http",dict(raw_hex=data.hex(),ticket=ticket,events=events,predict_calls=predict_calls,response_status=response.status_code,session_dir=str(cfg.sessions_resolved/sid)))
            ends=[json.loads(b.split("\ndata: ",1)[1]) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event: turn_end")]
            assert len(ends)==1 and ends[0]["status"]=="completed"
            refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"] and answer["requirement_outcomes"][0]["status"]=="answered",answer
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    with use_agent_context(manager.get(sid).context):
        receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="what_if_simulation")
        _,_,raw,_=load_receipt_result(session_id=sid,receipt_id=receipt["id"])
    n=raw["effective_rows"];pred=raw["scenario_predictions"]
    assert raw["baseline"]==round(sum(pred["baseline"])/n,4) and raw["projected"]==round(sum(pred["projected"])/n,4)
    assert raw["model_identity"]["kind"]=="regression" and raw["model_reused"] is True
    assert [name for name in model.calls if name!="tool_search"]==["start_analysis","regression_analysis","what_if_simulation"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    with use_agent_context(manager.get(sid).context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")

    loop=manager.get(sid);trained=next(r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="regression_analysis")
    training,training_binding,training_plan,training_detail=inspect_receipt(trained)
    actual,scenario_binding,scenario_plan,scenario_detail=inspect_receipt(receipt);assert actual==raw
    _s3_distribution_id_save("simulation_model_raw",dict(training_receipt=trained,training=training,training_binding=training_binding,training_plan=training_plan,receipt=receipt,raw=raw,binding=scenario_binding,plan=scenario_plan,plan_originals=plan_originals,predict_calls=predict_calls,answer=answer,saved=saved,refreshed=refreshed))
    assert trained["arguments"]==train[1] and receipt["arguments"]=={"name":"experiment","mode":"predict","target_col":"target","feature_changes":"{\"x\":10}"}
    source=pd.read_csv(io.BytesIO(data));assert len(source)==40 and source.columns.tolist()==["x","z","target"]
    X=source[["x","z"]].to_numpy(dtype=float);changed=X.copy();changed[:,0]=changed[:,0]*1.1
    assert len(predict_calls)==3 and all(record["session_id"]==sid for record in predict_calls)
    holdout=[record for record in predict_calls if len(record["input"])==8];base=[record for record in predict_calls if record["input"]==X.tolist()];projected=[record for record in predict_calls if record["input"]==changed.tolist()]
    assert len(holdout)==len(base)==len(projected)==1 and len({record["model_id"] for record in predict_calls})==1
    actual_model=observed_models[base[0]["model_id"]];assert type(actual_model) is RandomForestRegressor
    assert actual_model.get_params(deep=False)["n_estimators"]==100 and actual_model.get_params(deep=False)["random_state"]==42
    with use_agent_context(loop.context):key=ml._model_key("experiment","regression","target")
    assert ml._trained_models[key] is actual_model
    metadata=ml._trained_model_metadata[key]
    assert metadata["kind"]=="regression" and metadata["target_col"]=="target" and metadata["feature_cols"]==["x","z"]
    with use_agent_context(loop.context):assert loop.context.workspace.get_data_identity("experiment")==metadata["data_identity"]==trained["data_identities"]["experiment"]==receipt["data_identities"]["experiment"]
    assert raw["model_identity"]=={key:metadata.get(key) for key in ("model_key","kind","target_col","feature_cols","data_identity")}
    assert raw["model_reused"] is True and raw["model_type"]=="RandomForestRegressor" and raw["feature_changes"]=={"x":10}
    assert raw["source_rows"]==raw["effective_rows"]==40 and raw["excluded_missing_rows"]==0
    assert training["evaluation"]["y_pred"]==holdout[0]["predictions"] and training["train_size"]==32 and training["test_size"]==8
    permutation=np.random.RandomState(42).permutation(40);assert holdout[0]["input"]==X[permutation[:8]].tolist()
    assert training["evaluation"]["y_true"]==source["target"].to_numpy(dtype=float)[permutation[:8]].tolist()
    assert raw["scenario_predictions"]=={"baseline":base[0]["predictions"],"projected":projected[0]["predictions"]}
    baseline_mean=sum(base[0]["predictions"])/40;projected_mean=sum(projected[0]["predictions"])/40;impact=projected_mean-baseline_mean
    expected={"baseline":round(baseline_mean,4),"projected":round(projected_mean,4),"impact":{"absolute":round(impact,4),"relative_pct":round(impact/abs(baseline_mean)*100,2) if baseline_mean else None}}
    assert all(raw[path]==value for path,value in expected.items()) and raw["claim_ceiling"]=="model_scenario"
    req=answer["source_snapshot"]["requirements"][0];assert req["gap"] is None
    claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,"claim")];visible_products=[]
    for path,value in expected.items():
        product=next(c for c in claims if c["basis_refs"][0]["result_path"]==[path]);visible_products.append(inspect_product(product,path,value,receipt))
        for trace in visible_products[-1]["traces"]:assert all(limit in visible_text(trace["rendered_text"]) for limit in raw["limitations"])
    assert registry.get("regression_analysis").func is original_train and registry.get("what_if_simulation").func is original_scenario and ml._classification_training_origin is original_c15_owner
    assert response.status_code==200 and not any(e=="error" for e,d in events)
    assert model is not auxiliary and manager.get(sid).client is model and manager.get(sid).auxiliary_llm_client is auxiliary
    assert answer["audit_status"]=="reviewed" and len(auxiliary.audit_requests)==1 and not model.audit_requests
    assert any(m.get("answer_ref")==saved["answer_ref"] and m.get("content")==answer["body"] for m in refreshed["messages"])
    answer_bytes=(cfg.sessions_resolved/sid/saved["answer_ref"]["path"]).read_bytes()
    assert "sha256:"+hashlib.sha256(answer_bytes).hexdigest()==saved["answer_ref"]["sha256"] and json.loads(answer_bytes)==answer
    assert "sha256:"+hashlib.sha256(answer["body"].encode("utf-8")).hexdigest()==answer["content_sha256"]==saved["answer_sha256"]
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown.is_file()
    markdown_bytes=markdown.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    _s3_distribution_id_save("simulation_model_complete",dict(raw_hex=data.hex(),ticket=ticket,events=events,predict_calls=predict_calls,training_receipt=trained,training=training,training_binding=training_binding,training_plan=training_plan,training_detail=training_detail,receipt=receipt,raw=raw,binding=scenario_binding,plan=scenario_plan,detail=scenario_detail,plan_originals=plan_originals,model_metadata={key:deepcopy(value) for key,value in metadata.items() if not key.startswith("_")},expected=expected,baseline_mean_unrounded=baseline_mean,projected_mean_unrounded=projected_mean,impact_unrounded=impact,visible_products=visible_products,answer=answer,saved=saved,refreshed=refreshed,md=exported,markdown_path=str(markdown),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,original_c15_owner_preserved=ml._classification_training_origin is original_c15_owner,provider_calls=0,session_dir=str(cfg.sessions_resolved/sid)))


@pytest.mark.parametrize("strategy",["keep","drop","fill_mean","fill_mode","fill_constant"])
def test_normal_app_cleaning_actual_new_table_partial_save_refresh_export(engine,strategy):
    import io,hashlib
    import pandas as pd
    from tests.test_trusted_publication_native_families import _operation_spec
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;args={"name":"experiment","missing_strategy":strategy,"fill_value":"0"}
    content="处理上传数据，将其命名为experiment；按指定缺失策略清洗全部列，保留新表和未解决缺失。"
    model=_NativeProductModel(content,"experiment","clean_data",args,[_operation_spec("clean_data",args,["experiment"])],expected_result_available=strategy not in {"fill_mean","fill_median"})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_cleaning_"+strategy
    frame=pd.DataFrame({"amount":[1.,None],"text":["a",None]});data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    partial=strategy in {"fill_mean","fill_median"}
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if partial else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];assert published_refs(answer,'effect') and not req["claim_ids"]
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
    handling=effect["details"]["missing_handling"]
    assert handling["filled"]==(0 if strategy in {"keep","drop"} else 1 if partial else 2)
    assert handling["remaining"]==(2 if strategy=="keep" else 1 if partial else 0)
    assert ("操作部分完成" if partial else "操作完成") in answer["body"] and "text" in answer["body"]
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])
        assert int(child.isna().sum().sum())==handling["remaining"]
        if strategy in {"fill_mean","fill_median","fill_mode"}:assert child["amount"].tolist()==[1.,1.]
        elif strategy=="fill_constant":assert child["amount"].tolist()==[1.,0.]
        elif strategy=="drop":assert len(child)==1
        assert int(manager.get(sid).context.workspace.get("experiment").isna().sum().sum())==2
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="clean_data")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]


@pytest.mark.parametrize("kind",["numeric","datetime","bool","numeric_with_suffix","category"])
def test_normal_app_type_conversion_actual_new_table_partial_save_refresh_export(engine,kind):
    import io,hashlib
    import pandas as pd
    from tests.test_trusted_publication_native_families import _operation_spec
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;args={"name":"experiment","column":"value","target_type":kind}
    content="处理上传数据，将其命名为experiment；按指定类型转换，保留新表并报告未转换坏值。"
    model=_NativeProductModel(content,"experiment","apply_type_conversion",args,[_operation_spec("apply_type_conversion",args,["experiment"])],expected_result_available=kind=="category")
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_conversion_"+kind
    values={"numeric":["1","bad"],"datetime":["2026-10-10","bad"],"bool":["yes","unknown"],"numeric_with_suffix":["1元","bad"],"category":["a","b"]}[kind]
    frame=pd.DataFrame({"value":values});data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    partial=kind!="category"
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if partial else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];assert published_refs(answer,'effect') and not req["claim_ids"]
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
    audit=effect["details"]["conversion_audit"][0]
    assert audit["converted_values"]==(1 if partial else 2) and audit["conversion_failures"]==(1 if partial else 0)
    assert audit["original_missing"]==0 and audit["new_missing"]==(1 if kind in {"numeric","datetime"} else 0)
    assert ("操作部分完成" if partial else "操作完成") in answer["body"] and "value" in answer["body"]
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])["value"]
        assert int(child.isna().sum())==audit["new_missing"]
        if kind=="category":assert str(child.dtype)=="category" and child.tolist()==["a","b"]
        elif kind in {"bool","numeric_with_suffix"}:assert child.iloc[1]==values[1]
        assert manager.get(sid).context.workspace.get("experiment")["value"].tolist()==values
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="apply_type_conversion")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]


@pytest.mark.parametrize("wire",["structured","legacy"])
def test_normal_app_transform_merge_two_uploads_actual_parents_sse_save_export(engine,wire):
    import io,hashlib
    from tests.test_trusted_publication_native_families import _operation_spec
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response
    _,cfg=engine
    args={"name":"experiment","operation":"merge"}
    if wire=="legacy":args["params"]='{"other_name":"second","on":"key","how":"outer"}'
    else:args.update(other_name="second",merge_on="key",merge_how="outer")
    content="加载两份输入，分别将其命名为experiment和将其命名为second；仅按key外连接并保留真实新表。"
    model=_NativeProductModel(content,"experiment","transform_data",args,[_operation_spec("transform_data",args,["experiment","second"])],business_datasets=["experiment","second"]);model.tickets={}
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_transform_merge_"+wire
    with app.test_client() as http:
        for name,data in [("experiment",b"key,amount\n1,10\n2,20\n"),("second",b"key,extra\n2,100\n3,200\n")]:
            ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),name+".csv")},content_type="multipart/form-data").get_json()
            assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.tickets[name]=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":list(model.tickets.values())})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"] and answer["requirement_outcomes"][0]["status"]=="answered",answer
    req=answer["source_snapshot"]["requirements"][0];assert published_refs(answer,'effect') and not req["claim_ids"]
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
    assert set(effect["before"]["source_data_identities"])=={"experiment","second"}
    assert len(effect["object"]["identity"]["parent_version_ids"])==2
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])
        assert child["key"].tolist()==[1,2,3] and child.loc[child["key"]==2,"extra"].iloc[0]==100
        assert child["amount"].notna().sum()==2 and child["extra"].notna().sum()==2
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


@pytest.mark.parametrize("delivery",["operation","table"])
def test_normal_app_transform_resample_partial_actual_values_sse_save_refresh_export(engine,delivery):
    import io,hashlib
    import pandas as pd
    from tests.test_trusted_publication_native_families import _operation_spec
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;args={"name":"experiment","operation":"resample","date_col":"day","freq":"D","resample_agg":{"amount":"sum"}}
    content="处理上传数据，将其命名为experiment；按日重采样，保留真实零、未知值、新表与未覆盖的原范围。"
    specs=[_operation_spec("transform_data",args,["experiment"])] if delivery=="operation" else [{"kind":"table","scope":{"datasets":["experiment"]}}]
    model=_NativeProductModel(content,"experiment","transform_data",args,specs,expected_result_available=False)
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_resample_"+delivery
    frame=pd.DataFrame({"day":["2026-10-01","2026-10-01","2026-10-03","2026-10-04","bad"],"amount":[1.,None,None,0.,100.]});data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]=="partial",answer
    req=answer["source_snapshot"]["requirements"][0]
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="transform_data")
    effect=next(e for e in answer["source_snapshot"]["effects"] if e["receipt_id"]==receipt["id"])
    assert effect["details"]["resample_audit"]=={"source_rows":5,"effective_rows":4,"excluded_rows":1,"missing_date_rows":0,"invalid_date_rows":1}
    if delivery=="operation":assert published_refs(answer,'effect') and not req["claim_ids"] and "操作部分完成" in answer["body"]
    else:
        claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
        table=next(c for c in claims if c["basis_refs"][0]["result_path"]==["measurement_records"])
        assert [r["amount"] for r in table["value"]]==[1.,None,None,0.] and "未知" in answer["body"]
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        child=manager.get(sid).context.workspace.get(effect["object"]["name"])
        assert child["amount"].fillna(-999).tolist()==[1.,-999,-999,0.]
        assert len(manager.get(sid).context.workspace.get("experiment"))==5
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    exported=export_assistant_reply(sid,answer["body"],"md")
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]


@pytest.mark.parametrize("case",["regular","constant","two","single","missing","nonfinite"])
def test_normal_app_distribution_actual_values_unknown_inference_sse_save_refresh_export(engine,case):
    import io,hashlib
    from copy import deepcopy
    from html.parser import HTMLParser
    from html import unescape
    from tests.support.rendered_text import has_record,visible_text
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;args={"name":"experiment","columns":"amount"}
    content="处理上传数据，将其命名为experiment；交付amount均值和完整分布统计，保留未知推断与排除范围。"
    scope={"datasets":["experiment"],"metrics":["amount"]}
    specs=[{"kind":"measurement","scope":dict(scope,quantity="mean")},{"kind":"table","scope":scope}]
    model=_NativeProductModel(content,"experiment","distribution_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case=='regular')
    auxiliary=_NativeProductModel(content,"experiment","distribution_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case=='regular')
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_distribution_"+case
    values={"regular":[1.,2.,3.,4.],"constant":[5.,5.,5.],"two":[1.,3.],"single":[7.],"missing":[None,None],"nonfinite":[1.,float("inf"),3.]}[case]
    frame=pd.DataFrame({"amount":pd.Series(values,dtype=float)});data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
        html_export=http.get("/api/sessions/"+sid+"/export?format=html").get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("answered" if case=="regular" else "partial"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    table=next(c for c in claims if c["basis_refs"][0]["result_path"]==["amount"])
    mean=next(c for c in claims if c["basis_refs"][0]["result_path"]==["amount","mean"])
    expected={"regular":2.5,"constant":5.,"two":2.,"single":7.,"missing":None,"nonfinite":2.}[case]
    assert table["value"]["mean"]==mean["value"]==expected
    assert table["value"]["quantile_interpolation"]=="linear"
    assert [table["value"]["quantiles"][k] for k in ["min","25%","50%","75%","max"]]=={
        "regular":[1.,1.75,2.5,3.25,4.],"constant":[5.]*5,"two":[1.,1.5,2.,2.5,3.],
        "single":[7.]*5,"missing":[None]*5,"nonfinite":[1.,1.5,2.,2.5,3.]}[case]
    assert table["value"]["observation"]["excluded_nonfinite"]==(1 if case=="nonfinite" else 0)
    # Mean is independently known for short/constant samples; the full table
    # still retains its separate unknown-inference gap and original root partial.
    assert bool(mean["target"].get("completion_gap"))==(case in {"missing","nonfinite"})
    assert bool(table["target"].get("completion_gap"))==(case!="regular")
    quantile_keys=["min","25%","50%","75%","max"]
    all_claims=answer["source_snapshot"]["claims"]
    scalar_quantiles=[]
    for key in quantile_keys:
        scalar=next(c for c in all_claims if c["basis_refs"][0]["result_path"]==["amount","quantiles",key])
        assert scalar["value"]==table["value"]["quantiles"][key]
        assert scalar["target"]["statistic"]==key and scalar["target"]["deliverable"]
        assert bool(scalar["target"].get("completion_gap"))==(case in {"missing","nonfinite"})
        scalar_quantiles.append(scalar)
    five_expected={"regular":[1.,1.75,2.5,3.25,4.],"constant":[5.]*5,"two":[1.,1.5,2.,2.5,3.],"single":[7.]*5,"missing":[None]*5,"nonfinite":[1.,1.5,2.,2.5,3.]}[case]
    assert [c["value"] for c in scalar_quantiles]==five_expected
    assert has_record(answer["body"],dict(zip(["最小值","25%分位数","中位数","75%分位数","最大值"],five_expected)))
    statistics={"regular":(4,1.118,0.,-1.36),"constant":(3,0.,None,None),"two":(2,1.,0.,-2.),"single":(1,0.,None,None),"missing":(0,None,None,None),"nonfinite":(2,1.,0.,-2.)}[case]
    assert has_record(answer["body"],{"有效观测数":statistics[0],"均值":expected,"总体标准差":statistics[1],"偏度":statistics[2],"峰度":statistics[3]})
    if case!="regular":assert table["value"]["normality_test"]["p_value"] is None and "未知" in answer["body"]
    else:assert table["value"]["normality_test"]["conclusion"]=="not_rejected"
    assert "不能证明正态" in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="distribution_analysis")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

    assert html_export["status"]=="exported" and html_export["format"]=="html"
    html_file=cfg.sessions_resolved.parent/html_export["artifact_path"]
    assert html_file.is_file()
    html_bytes=html_file.read_bytes();html_body=html_bytes.decode("utf-8")
    class ExportBodyText(HTMLParser):
        def __init__(self):super().__init__();self.in_body=False;self.parts=[]
        def handle_starttag(self,tag,attrs):
            if tag=="body":self.in_body=True
        def handle_endtag(self,tag):
            if tag=="body":self.in_body=False
        def handle_data(self,data):
            if self.in_body:self.parts.append(data)
    public_html=ExportBodyText();public_html.feed(html_body)
    assert "".join(unescape(visible_text(answer["body"])).split()) in "".join("".join(public_html.parts).split())
    assert answer["answer_id"] in html_body
    assert "quantile_interpolation" not in answer["body"] and '"normality_test"' not in answer["body"]
    assert "总体标准差" in answer["body"] and "75%分位数" in answer["body"] and "非有限值排除数" in answer["body"]
    assert "<table>" in html_body and "Shapiro–Wilk" in html_body
    assert ("未拒绝正态性" if case=="regular" else "未知") in answer["body"]
    if case=="regular":assert "0.9718770585603881" in answer["body"]
    if case=="nonfinite":assert "原范围" in answer["body"]

    _s3_distribution_id_save("normal_distribution_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,events=events,answer=answer,saved=saved,refreshed=refreshed,table=table,mean=mean,scalar_quantiles=scalar_quantiles,html=html_body,markdown_export=exported,html_export=html_export,markdown_path=str(markdown_file),html_path=str(html_file),markdown_bytes=len(markdown_bytes),html_bytes=len(html_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),html_sha256=hashlib.sha256(html_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["ordered","sets","aggregate","rates","missing","zero","inferred"])
def test_normal_app_funnel_actual_upload_exact_plan_full_results_sse_save_refresh_export(engine,case):
    import io,hashlib
    from copy import deepcopy
    from tests.support.rendered_text import has_record,has_number,has_pair,visible_text
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine
    content="分析上传数据，将其命名为experiment；交付指定漏斗的步骤、整体比例和分组，保留未知与方法边界。"
    if case in {"ordered","sets"}:
        frame=pd.DataFrame({"uid":[1]*3,"event":["B","A","B"],"time":["2026-01-01 09:00","2026-01-01 10:00","2026-01-01 11:00"]})
        args={"mode":"steps","user_col":"uid","event_col":"event","steps":"A,B","time_col":"time" if case=="ordered" else ""}
        expected=[1,1];overall=1.
    elif case=="rates":
        frame=pd.DataFrame({"A":[1.]*100,"B":[1.]*10+[0.]*90,"dim":["X"]*10+["Y"]*90})
        args={"mode":"rates","rate_cols":"A,B","dimension":"dim"};expected=[None,None];overall=.1
    else:
        frame=pd.DataFrame({"step":["A","B","A","B"],"count":[10,10,90,0],"dim":["X","X","Y","Y"]})
        args={"mode":"aggregate","step_col":"step","count_col":"count","steps":"A,B","dimension":"dim"};expected=[100,10];overall=.1
        if case=="missing":frame=frame.iloc[[0,2]];expected=[100,None];overall=None
        if case=="zero":frame["count"]=0;expected=[0,0];overall=None
        if case=="inferred":args["steps"]=""
    params={"funnel_mode":args["mode"],"funnel_steps":args.get("steps",""),"funnel_dimension":args.get("dimension","")}
    scope={"datasets":["experiment"],"parameters":params}
    specs=[{"kind":"table","scope":dict(scope,parameters=dict(params,funnel_output="steps"))},
           {"kind":"measurement","scope":dict(scope,quantity="value",parameters=dict(params,funnel_output="overall_conversion"))}]
    if args.get("dimension"):specs.append({"kind":"table","scope":dict(scope,parameters=dict(params,funnel_output="dimension_funnels"))})
    model=_NativeProductModel(content,"experiment","funnel_analysis",deepcopy(dict(name="experiment",**args)),deepcopy(specs),expected_result_available=case not in {'missing','zero'})
    auxiliary=_NativeProductModel(content,"experiment","funnel_analysis",deepcopy(dict(name="experiment",**args)),deepcopy(specs),expected_result_available=case not in {'missing','zero'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_funnel_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case in {"missing","zero"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    assert [s["count"] for s in values["steps"]]==expected and values["overall_conversion"]==overall
    if args.get("dimension"):assert set(values["dimension_funnels"])=={"X","Y"}
    step_names=["A","B"]
    step_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["steps"])
    step_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==step_claim["id"] and t.get("disposition")=="accepted")
    assert step_trace in answer["body"]
    overall_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["overall_conversion"])
    overall_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==overall_claim["id"] and t.get("disposition")=="accepted")
    assert overall_trace in answer["body"]
    assert "overall_conversion：未知" in visible_text(overall_trace) if overall is None else has_number(overall_trace,"overall_conversion",overall)
    for label,count in zip(step_names,expected):assert has_record(step_trace,{"step":label,"count":count})
    assert values["steps"][1]["step_conversion"]==overall
    assert has_record(step_trace,{"step":"B","step_conversion":overall})
    group_sections={}
    if args.get("dimension"):
        group_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["dimension_funnels"])
        group_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==group_claim["id"] and t.get("disposition")=="accepted")
        assert group_trace in answer["body"]
        assert group_trace.count("\n\nX\n\n")==group_trace.count("\n\nY\n\n")==1
        group_sections={"X":group_trace.split("\n\nX\n\n",1)[1].split("\n\nY\n\n",1)[0],"Y":group_trace.split("\n\nY\n\n",1)[1]}
        group_counts={"X":[10,10],"Y":[90,0]} if case not in {"rates","missing","zero"} else {"X":[None,None],"Y":[None,None]} if case=="rates" else {"X":[10,None],"Y":[90,None]} if case=="missing" else {"X":[0,0],"Y":[0,0]}
        for label,counts in group_counts.items():
            part=values["dimension_funnels"][label];ratio=None if case in {"missing","zero"} else 1. if label=="X" else 0.
            assert [s["count"] for s in part["steps"]]==counts and part["overall_conversion"]==ratio
            assert part["steps"][1]["step_conversion"]==ratio
            for step,count in zip(step_names,counts):assert has_record(group_sections[label],{"step":step,"count":count})
            assert has_record(group_sections[label],{"step":"B","step_conversion":ratio})
            assert has_pair(group_sections[label],"overall_conversion","未知") if ratio is None else has_number(group_sections[label],"overall_conversion",ratio)
    if case=="rates":
        assert [s["cumulative_rate"] for s in values["steps"]]==[1.,.1]
        assert [s["effective_n"] for s in values["steps"]]==[100,100]
        for step,value in zip(step_names,[1.,.1]):assert has_record(step_trace,{"step":step,"count":None,"cumulative_rate":value,"effective_n":100})
        for label,rates,n in [("X",[1.,1.],10),("Y",[1.,0.],90)]:
            part=values["dimension_funnels"][label]
            assert [s["cumulative_rate"] for s in part["steps"]]==rates and [s["effective_n"] for s in part["steps"]]==[n,n]
            for step,value in zip(step_names,rates):assert has_record(group_sections[label],{"step":step,"count":None,"cumulative_rate":value,"effective_n":n})
    if case=="rates":assert "累积率列均值之比" in answer["body"] and values["steps"][1]["cumulative_rate"]==.1
    if case=="sets":assert "集合包含" in answer["body"]
    if case=="inferred":assert "降序推断" in answer["body"]
    if case in {"missing","zero"}:assert "未知" in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="funnel_analysis")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

    assert receipt["arguments"]==dict(name="experiment",**args) and receipt["plan_sha256"]
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    assert all(c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"] for c in claims)
    assert values["steps"][0]["step"]=="A" and values["steps"][1]["step"]=="B"
    if case=="inferred":assert receipt["arguments"]["steps"]=="" and step_claim["target"]["business_product"]["parameters"]["funnel_steps"]==""
    if case=="ordered":assert step_claim["target"]["business_product"]["parameters"]["funnel_time_col"]=="time"
    if case=="sets":assert step_claim["target"]["business_product"]["parameters"]["funnel_time_col"]==""
    _s3_distribution_id_save("normal_funnel_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,receipt=receipt,group_sections=group_sections,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["regular","excluded","month_end","event_column","duplicate","single_month"])
def test_normal_app_cohort_complete_months_actual_scope_sse_save_refresh_export(engine,case):
    import io,hashlib
    from copy import deepcopy
    from tests.support.rendered_text import table_rows,has_pair,has_number,visible_text
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from tests.test_trusted_publication_native_families import _cohort_axis_frame
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=_cohort_axis_frame()
    if case=="excluded":frame=pd.concat([frame,pd.DataFrame({"user":[None,"u4","u5",None],"day":["2026-03-02",None,"bad-date","bad-date"]})],ignore_index=True)
    if case=="month_end":frame.loc[1,"day"]="2026-03-31"
    if case=="duplicate":frame=pd.concat([frame,frame],ignore_index=True)
    if case=="single_month":frame=frame.iloc[[0,2]]
    args={"name":"experiment","user_col":"user","time_col":"day","event_col":"type" if case=="event_column" else ""}
    content="分析上传数据，将其命名为experiment；按user和day报告首次观测月的完整去重用户留存矩阵与真实排除范围。"
    params={"cohort_user_col":"user","cohort_time_col":"day","cohort_event_col":args["event_col"]}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"parameters":dict(params,cohort_output=output)}} for output in ["cohorts","observation"]]
    model=_NativeProductModel(content,"experiment","cohort_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case!='excluded')
    auxiliary=_NativeProductModel(content,"experiment","cohort_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case!='excluded')
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_cohort_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case=="excluded" else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    rows=values["cohorts"];assert rows[0]["size"]==2 and rows[0]["retention"]["month_0"]==100.
    if case=="single_month":assert len(rows)==1 and rows[0]["retention"]=={"month_0":100.}
    else:
        assert rows[0]["retention"]=={"month_0":100.,"month_1":0.,"month_2":50.}
        assert rows[1]["retention"]=={"month_0":100.,"month_1":0.,"month_2":None}
        assert rows[0]["user_counts"]=={"month_0":2,"month_1":0,"month_2":1} and "未知" in answer["body"]
    expected_rows=[{"cohort":"2026-01","size":2,"retention":{"month_0":100.,"month_1":0.,"month_2":50.},"user_counts":{"month_0":2,"month_1":0,"month_2":1}},
        {"cohort":"2026-02","size":1,"retention":{"month_0":100.,"month_1":0.,"month_2":None},"user_counts":{"month_0":1,"month_1":0,"month_2":None}}]
    if case=="single_month":expected_rows=[{"cohort":"2026-01","size":2,"retention":{"month_0":100.},"user_counts":{"month_0":2}}]
    assert rows==expected_rows
    matrix_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["cohorts"])
    matrix_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==matrix_claim["id"] and t.get("disposition")=="accepted")
    assert matrix_trace in answer["body"] and bool(matrix_claim["target"].get("completion_gap"))==(case=="excluded")
    assert table_rows(matrix_trace)[0]==[["cohort","size"]]+[[r["cohort"],str(r["size"])] for r in expected_rows]
    visible_sections=[]
    for i,row in enumerate(expected_rows,1):
        marker="\n\n第 "+str(i)+" 项\n\n"
        assert matrix_trace.count(marker)==1
        section=matrix_trace.split(marker,1)[1]
        if i<len(expected_rows):section=section.split("\n\n第 "+str(i+1)+" 项\n\n",1)[0]
        retention=section.split("retention\n\n",1)[1].split("\n\nuser\\_counts\n\n",1)[0]
        counts=section.split("\n\nuser\\_counts\n\n",1)[1]
        for key,part in [("retention",retention),("user_counts",counts)]:
            shown=table_rows(part)[0]
            assert shown[0]==["字段","原值"] and [r[0] for r in shown[1:]]==list(row[key])
            for month,value in row[key].items():
                assert has_pair(part,month,"未知") if value is None else has_number(part,month,value)
        visible_sections.append({"cohort":row["cohort"],"retention":retention,"user_counts":counts})
    audit=values["observation"]
    assert audit["source_rows"]==len(frame) and audit["excluded_rows"]==(4 if case=="excluded" else 0)
    assert audit["effective_rows"]==(2 if case=="single_month" else 8 if case=="duplicate" else 4)
    expected_audit={"source_rows":2 if case=="single_month" else 8 if case in {"duplicate","excluded"} else 4,
        "effective_rows":2 if case=="single_month" else 8 if case=="duplicate" else 4,"excluded_rows":4 if case=="excluded" else 0,
        "missing_user_rows":2 if case=="excluded" else 0,"missing_time_rows":1 if case=="excluded" else 0,"invalid_time_rows":2 if case=="excluded" else 0}
    assert audit==expected_audit
    audit_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["observation"])
    audit_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==audit_claim["id"] and t.get("disposition")=="accepted")
    assert audit_trace in answer["body"]
    for field,value in expected_audit.items():assert has_number(audit_trace,field,value)
    window=["2026-01-01","2026-01-15" if case=="single_month" else "2026-03-31" if case=="month_end" else "2026-03-01"]
    assert all(day in matrix_trace for day in window)
    assert all(limit in visible_text(matrix_trace) for limit in ["首次观测事件不等于真实首次","不能解释为零留存","event_col仅声明事件列，不筛选事件值"])
    assert "首次观测" in answer["body"] and "末月可能不完整" in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="cohort_analysis")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

    assert receipt["arguments"]==args and receipt["plan_sha256"]
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    assert all(c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"] for c in claims)
    assert matrix_claim["target"]["business_product"]["parameters"]==dict(params,cohort_output="cohorts")
    _s3_distribution_id_save("normal_cohort_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,rows=rows,expected_rows=expected_rows,observation=audit,receipt=receipt,visible_sections=visible_sections,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["regular","constant","singletons","missing","duplicate","single_cluster"])
def test_normal_app_segmentation_actual_clusters_unknown_std_scope_sse_save_refresh_export(engine,case):
    import io,hashlib
    from copy import deepcopy
    from decimal import Decimal
    from tests.support.rendered_text import table_rows,has_record,has_number
    from data_agent.agent.context import use_agent_context
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=pd.DataFrame({"x":[0.,0.,10.,10.],"y":[1.,3.,11.,13.]});requested=2;expected=2
    if case=="constant":frame=pd.DataFrame({"x":[1.]*4,"y":[2.]*4});requested=3;expected=1
    elif case=="singletons":frame=pd.DataFrame({"x":[1.,10.,100.],"y":[2.,20.,200.]});requested=expected=3
    elif case=="missing":frame.loc[4]=[None,15.]
    elif case=="duplicate":frame=pd.DataFrame({"x":[0.,0.,0.,10.,10.,10.],"y":[1.,1.,1.,11.,11.,11.]})
    elif case=="single_cluster":frame=pd.DataFrame({"x":[1.,2.,3.],"y":[2.,3.,4.]});requested=expected=1
    content="分析上传数据，将其命名为experiment；按x和y聚类，交付实际非空簇、请求与实际簇数和排除范围，保留未知及方法边界。"
    args={"name":"experiment","features":"x,y","n_clusters":requested}
    params={"segmentation_features":["x","y"],"segmentation_n_clusters":requested}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":["x","y"],"parameters":dict(params,segmentation_output=output)}} for output in ["clusters","observation"]]
    specs += [{"kind":"measurement","scope":{"datasets":["experiment"],"metrics":["x","y"],"quantity":"count","parameters":dict(params,segmentation_output=output)}} for output in ["requested_n_clusters","n_clusters"]]
    model=_NativeProductModel(content,"experiment","segmentation_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case not in {'constant','singletons','missing'})
    auxiliary=_NativeProductModel(content,"experiment","segmentation_analysis",deepcopy(args),deepcopy(specs),expected_result_available=case not in {'constant','singletons','missing'})
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_seg_"+case
    data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert answer["audit_status"]=="reviewed" and saved["answer_ref"]["answer_id"]==answer["answer_id"]
    assert auxiliary.audit_requests and not model.audit_requests
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]==("partial" if case in {"constant","singletons","missing"} else "answered"),answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
    assert values["requested_n_clusters"]==requested and values["n_clusters"]==expected==len(values["clusters"])
    assert all(c["size"]>0 for c in values["clusters"])
    assert values["observation"]=={"source_rows":len(frame),"effective_rows":4 if case=="missing" else len(frame),"excluded_rows":1 if case=="missing" else 0,"missing_by_feature":{"x":1 if case=="missing" else 0,"y":0}}
    assert sum(c["size"] for c in values["clusters"])==values["observation"]["effective_rows"]
    if case=="singletons":assert all(c["profile"]["x"]["std"] is None for c in values["clusters"]) and "未知" in answer["body"]
    if case=="constant":assert values["clusters"][0]["profile"]["x"]=={"mean":1.,"std":0.} and "不能制造" in answer["body"]
    if case in {"regular","missing"}:
        ordered=sorted(values["clusters"],key=lambda c:c["profile"]["x"]["mean"])
        assert [c["profile"]["y"] for c in ordered]==[{"mean":2.,"std":1.4142},{"mean":12.,"std":1.4142}]
    clusters=values["clusters"]
    expected_profiles=[{"size":2,"percentage":50.,"profile":{"x":{"mean":0.,"std":0.},"y":{"mean":2.,"std":1.4142}}},
        {"size":2,"percentage":50.,"profile":{"x":{"mean":10.,"std":0.},"y":{"mean":12.,"std":1.4142}}}]
    if case=="constant":expected_profiles=[{"size":4,"percentage":100.,"profile":{"x":{"mean":1.,"std":0.},"y":{"mean":2.,"std":0.}}}]
    elif case=="singletons":expected_profiles=[{"size":1,"percentage":33.33,"profile":{"x":{"mean":x,"std":None},"y":{"mean":2*x,"std":None}}} for x in [1.,10.,100.]]
    elif case=="duplicate":expected_profiles=[{"size":3,"percentage":50.,"profile":{"x":{"mean":0.,"std":0.},"y":{"mean":1.,"std":0.}}},{"size":3,"percentage":50.,"profile":{"x":{"mean":10.,"std":0.},"y":{"mean":11.,"std":0.}}}]
    elif case=="single_cluster":expected_profiles=[{"size":3,"percentage":100.,"profile":{"x":{"mean":2.,"std":1.},"y":{"mean":3.,"std":1.}}}]
    assert [{k:c[k] for k in ("size","percentage","profile")} for c in sorted(clusters,key=lambda c:c["profile"]["x"]["mean"])]==expected_profiles
    cluster_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["clusters"])
    cluster_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==cluster_claim["id"] and t.get("disposition")=="accepted")
    assert cluster_trace in answer["body"] and bool(cluster_claim["target"].get("completion_gap"))==(case in {"constant","singletons","missing"})
    outer=table_rows(cluster_trace)[0]
    assert set(outer[0])=={"cluster_id","percentage","size"} and len(outer)==len(clusters)+1
    source_by_id={c["cluster_id"]:c for c in clusters}
    assert len(source_by_id)==len(clusters)
    displayed_ids=[];display_profiles=[]
    for i,shown in enumerate(outer[1:],1):
        cid=int(shown[outer[0].index("cluster_id")]);assert Decimal(shown[outer[0].index("cluster_id")])==cid and cid in source_by_id
        cluster=source_by_id[cid];displayed_ids.append(cid)
        assert Decimal(shown[outer[0].index("size")])==cluster["size"] and Decimal(shown[outer[0].index("percentage")])==Decimal(str(cluster["percentage"]))
        marker="\n\n第 "+str(i)+" 项\n\n"
        assert cluster_trace.count(marker)==1
        section=cluster_trace.split(marker,1)[1]
        if i<len(clusters):section=section.split("\n\n第 "+str(i+1)+" 项\n\n",1)[0]
        profile=section.split("profile\n\n",1)[1]
        shown_profile=table_rows(profile)[0]
        assert set(shown_profile[0])=={"条目","mean","std"} and len(shown_profile)==3
        assert {r[shown_profile[0].index("条目")] for r in shown_profile[1:]}=={"x","y"}
        for feature,stats in cluster["profile"].items():assert has_record(profile,{"条目":feature,"mean":stats["mean"],"std":stats["std"]})
        display_profiles.append({"cluster_id":cid,"profile":profile})
    assert len(set(displayed_ids))==len(clusters) and set(displayed_ids)==set(source_by_id)
    for key,value in [("requested_n_clusters",requested),("n_clusters",expected)]:
        count_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==[key])
        count_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==count_claim["id"] and t.get("disposition")=="accepted")
        assert count_trace in answer["body"] and has_number(count_trace.split("\n\n",1)[0],key,value)
        assert not count_claim["target"].get("completion_gap"), "Known requested/actual cluster counts retain their independent availability."
    audit_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["observation"])
    audit_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==audit_claim["id"] and t.get("disposition")=="accepted")
    assert audit_trace in answer["body"]
    assert not audit_claim["target"].get("completion_gap"), "The truthful exclusion audit remains available when cluster descriptions are partial."
    for key in ("source_rows","effective_rows","excluded_rows"):assert has_number(audit_trace,key,values["observation"][key])
    missing_trace=audit_trace.split("\n\nmissing\\_by\\_feature\n\n",1)[1]
    assert has_number(missing_trace,"x",1 if case=="missing" else 0) and has_number(missing_trace,"y",0)
    assert "不证明因果" in answer["body"] and "输入记录" in answer["body"]
    assert "NaN" not in answer["body"] and "Infinity" not in answer["body"]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="segmentation_analysis")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

    assert receipt["arguments"]==args and receipt["plan_sha256"]
    assert any(origin.get("file_sha256")==ticket["sha256"] for origin in receipt["data_identities"]["experiment"].get("source_origins",[]))
    assert all(c["basis_refs"][0]["receipt_id"]==receipt["id"] and c["basis_refs"][0]["data_identities"]==receipt["data_identities"] for c in claims)
    assert cluster_claim["target"]["business_product"]["parameters"]==dict(params,segmentation_output="clusters")
    _s3_distribution_id_save("normal_segmentation_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,values=values,expected_profiles=expected_profiles,receipt=receipt,display_profiles=display_profiles,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))


@pytest.mark.parametrize("case",["descending","ascending","columns","oversized","save","operation_only"])
def test_normal_app_topn_original_precision_exact_range_and_real_effect_sse_save_refresh_export(engine,case,monkeypatch):
    import io,hashlib
    from copy import deepcopy
    from decimal import Decimal
    from tests.support.rendered_text import table_rows,has_record,has_number,visible_text
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.products import read_products
    import pandas as pd
    from tests.test_trusted_publication_native_families import _operation_spec
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.tools.report import export_assistant_reply
    _,cfg=engine;frame=pd.DataFrame({"id":["A","B","C","D"],"amount":[.123456789012345,.223456789012345,.323456789012345,.423456789012345]})
    ascending=case=="ascending";columns="id" if case=="columns" else "";n=10 if case=="oversized" else 2
    content="分析上传数据，将其命名为experiment；按amount交付指定记录排行，保留原值与真实范围，并按指定参数保存新表。"
    args={"name":"experiment","sort_by":"amount","n":n,"ascending":ascending,"columns":columns}
    selected=["id"] if columns else ["id","amount"]
    params={"topn_sort_by":"amount","topn_ascending":ascending,"topn_n":n,"topn_columns":selected}
    specs=[{"kind":"table","scope":{"datasets":["experiment"],"metrics":selected,"parameters":dict(params,topn_output=output)}} for output in ["records","observation"]]
    specs += [{"kind":"measurement","scope":{"datasets":["experiment"],"metrics":selected,"quantity":"count","parameters":dict(params,topn_output="n")}}]
    if case in {"save","operation_only"}:
        args["save_as"]="ranked"
        if case=="operation_only":specs=[]
        specs.append(_operation_spec("top_n",args,["experiment"]))
    class RankingModel(_NativeProductModel):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw)
            if case=="save":
                # The second read observes the completed write in a fresh
                # actual request frame, never an old response's source snapshot.
                self.actions.append(("top_n",{k:v for k,v in args.items() if k!="save_as"}))
        def chat(self,*a,**kw):
            response=super().chat(*a,**kw)
            if any(c.name=="top_n" for c in response.tool_calls):request_threads.append(get_ident())
            return response
    model=RankingModel(content,"experiment","top_n",deepcopy(args),deepcopy(specs))
    auxiliary=_NativeProductModel(content,"experiment","top_n",deepcopy(args),deepcopy(specs))
    from threading import get_ident
    from functools import wraps
    from data_agent.tools.registry import registry
    execution_threads=[];request_threads=[];execution_calls=[]
    from data_agent.tools.registry import get_read_only_tools
    assert "top_n" not in get_read_only_tools(registry,for_parallel=True)
    original_execute=registry.execute
    @wraps(original_execute)
    def observe_execute(name,params):
        if name=="top_n":execution_threads.append(get_ident());execution_calls.append(deepcopy(params))
        return original_execute(name,params)
    monkeypatch.setattr(registry,"execute",observe_execute)
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:auxiliary)
    app=create_app();app.config["agent_manager"]=manager;sid="s3_tn_"+case;data=frame.to_csv(index=False).encode("utf-8")
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
        assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();model.ticket=ticket
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"];assert len(ends)==1 and ends[0]["status"]=="completed",events
        refreshed=http.get("/api/sessions/"+sid).get_json()
    assert len(execution_threads)==(2 if case=="save" else 1)
    assert execution_threads==request_threads
    saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
    assert model is not auxiliary and loop.client is model and loop.auxiliary_llm_client is auxiliary
    assert response.status_code==200 and not any(kind=="error" for kind,value in events)
    assert saved["answer_ref"]["answer_id"]==answer["answer_id"]
    if case == 'operation_only':
        assert answer['audit_status']=='not_applicable' and not auxiliary.audit_requests
        trace, = [t for t in answer['render_trace'] if t['kind']=='request']
        checked = {c['kind']: c['support_refs'] for c in trace['host_obligation_checks']}
        assert set(checked) == {'presentation','result','operation'}
        assert set(checked['result']) == set(published_refs(answer,'claim'))
        assert checked['operation'] == published_refs(answer,'effect')
        from data_agent.agent.publication.presentation_scope import mechanical_settlements
        snapshot = answer['source_snapshot']
        requirement, = snapshot['requirements']
        without_effect, pending = mechanical_settlements(
            requirement, snapshot['claims'], set(checked['result']), effects=snapshot['effects'])
        assert {c['kind'] for c in without_effect} == {'presentation','result'}
        assert [d['kind'] for d in pending] == ['operation']
        without_rank, pending = mechanical_settlements(
            requirement, snapshot['claims'], set(checked['operation']), effects=snapshot['effects'])
        assert [c['kind'] for c in without_rank] == ['operation']
        assert any(d.get('kind') == 'result' for d in pending)
    else:
        assert answer["audit_status"]=="reviewed" and auxiliary.audit_requests
    assert not model.audit_requests
    top_receipts=[r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="top_n"]
    assert len(top_receipts)==(2 if case=="save" else 1)
    assert execution_calls==([args,{k:v for k,v in args.items() if k!="save_as"}] if case=="save" else [args])
    receipt_by_id={r["id"]:r for r in top_receipts}
    writes=[r for r in top_receipts if r["arguments"].get("save_as")]
    reads=[r for r in top_receipts if not r["arguments"].get("save_as")]
    assert len(writes)==(1 if case in {"save","operation_only"} else 0) and len(reads)==(0 if case=="operation_only" else 1)
    assert all(r["plan_sha256"] and r["step_id"] and any(origin.get("file_sha256")==ticket["sha256"] for origin in r["data_identities"]["experiment"].get("source_origins",[])) for r in top_receipts)
    assert answer["body"]==saved["content"]==ends[0]["reply_content"]
    assert answer["requirement_outcomes"][0]["status"]=="answered",answer
    req=answer["source_snapshot"]["requirements"][0];claims=[c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')]
    owner_product_observations=[]
    if case!="operation_only":
        values={c["basis_refs"][0]["result_path"][0]:c["value"] for c in claims}
        assert [r["id"] for r in values["records"]]==(["A","B"] if ascending else ["D","C","B","A"] if n==10 else ["D","C"])
        assert values["n"]==min(n,4) and values["observation"]=={"source_rows":4,"returned_rows":min(n,4)}
        if not columns:assert values["records"][0]["amount"]==(.123456789012345 if ascending else .423456789012345)
        assert "输入记录" in answer["body"] and "不预先舍入" in answer["body"]
        amounts={"A":.123456789012345,"B":.223456789012345,"C":.323456789012345,"D":.423456789012345}
        expected_ids=["A","B"] if ascending else ["D","C","B","A"] if n==10 else ["D","C"]
        expected_records=[dict({"id":identifier},**({"amount":amounts[identifier]} if "amount" in selected else {})) for identifier in expected_ids]
        assert values["records"]==expected_records and all(set(row)==set(selected) for row in values["records"])
        if case=="save":
            rank_claims=[c for c in claims if c["basis_refs"][0]["result_path"]==["records"]]
            assert rank_claims, "The original requested ranking must actually be accepted and displayed."
            available_products=[];rank_owners=[]
            with use_agent_context(loop.context):
                for actual_owner in top_receipts:
                    observation={"receipt_id":actual_owner["id"],"arguments":deepcopy(actual_owner["arguments"]),"returned":False}
                    owner_product_observations.append(observation)
                    try:actual_products,actual_gaps=read_products(loop.context.analysis_state,actual_owner)
                    except ValueError as exc:
                        observation.update(raised_type=type(exc).__name__,raised_code=getattr(exc,"code",None),raised_message=str(exc))
                        continue
                    observation.update(returned=True,products=deepcopy(actual_products),gaps=deepcopy(actual_gaps))
                    available_products.extend((actual_owner,product) for product in actual_products)
            expected_by_path={"records":expected_records,"observation":{"source_rows":4,"returned_rows":min(n,4)},"n":min(n,4)}
            selected_products=[c for c in claims if c["basis_refs"][0]["result_path"] in [["records"],["observation"],["n"]]]
            assert {c["basis_refs"][0]["result_path"][0] for c in selected_products}==set(expected_by_path)
            assert len({c["id"] for c in selected_products})==len(selected_products)
            for claim in selected_products:
                output=claim["basis_refs"][0]["result_path"][0]
                matching=[(actual_owner,product) for actual_owner,product in available_products if product["id"]==claim["id"]]
                assert len(matching)==1, "Every accepted product must identify one real currently verified native product."
                actual_owner,actual_product=matching[0]
                assert actual_product["value"]==claim["value"]==expected_by_path[output]
                assert actual_product["basis_refs"]==claim["basis_refs"] and claim["basis_refs"][0]["receipt_id"]==actual_owner["id"]
                assert actual_product["target"]["business_product"]==claim["target"]["business_product"]
                assert claim["target"]["business_product"]["parameters"]==dict(params,topn_output=output)
                assert actual_product["scope"]["dataset"]==claim["scope"]["dataset"]=="experiment" and actual_product["target"]["business_product"]["metrics"]==selected
                assert {k:v for k,v in actual_owner["arguments"].items() if k!="save_as"}=={k:v for k,v in args.items() if k!="save_as"}
                assert actual_owner["data_identities"]["experiment"]==req["business_context"]["source_data_identities"]["experiment"]
                assert actual_owner["plan_sha256"] and actual_owner["step_id"]
                assert any(d["id"] in actual_owner["required_delivery_ids"] and d["requirement_id"]==req["id"] and d["scope"].get("parameters",{}).get("topn_output")==output for d in actual_owner["execution_deliveries"])
                if actual_owner["arguments"].get("save_as"):assert actual_owner["id"]==writes[0]["id"] and actual_owner["arguments"]["save_as"]=="ranked"
                else:assert actual_owner["id"]==reads[0]["id"]
                assert claim["id"] in set(req.get("claim_ids",[])+req.get("product_claim_ids",[]))
                traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
                assert traces
                for trace in traces:
                    rendered=trace["rendered_text"]
                    assert req["id"] in trace["requirement_ids"] and answer["body"][trace["start"]:trace["end"]]==rendered
                    if output=="records":
                        shown=table_rows(rendered)[0]
                        assert shown[0]==selected and len(shown)==len(expected_records)+1
                        for displayed,expected_row in zip(shown[1:],expected_records):
                            assert displayed[selected.index("id")]==expected_row["id"]
                            if "amount" in selected:assert Decimal(displayed[selected.index("amount")])==Decimal(str(expected_row["amount"]))
                        assert ("升序" if ascending else "降序") in rendered and "请求前 "+str(n)+" 条记录" in rendered
                    elif output=="observation":assert has_record(rendered,{"源表记录数":4,"实际返回记录数":min(n,4)})
                    else:assert has_number(rendered.split("\n\n",1)[0],"n",min(n,4))
                if output=="records":rank_owners.append(actual_owner)
            assert len(rank_owners)==len(rank_claims)
        else:
            rank_claims=[c for c in claims if c["basis_refs"][0]["result_path"]==["records"]]
            assert len(rank_claims)==1
            rank_claim=rank_claims[0];rank_owner=receipt_by_id[rank_claim["basis_refs"][0]["receipt_id"]]
            available_records=[]
            with use_agent_context(loop.context):
                for actual_owner in top_receipts:
                    observation={"receipt_id":actual_owner["id"],"arguments":deepcopy(actual_owner["arguments"]),"returned":False}
                    owner_product_observations.append(observation)
                    try:actual_products,actual_gaps=read_products(loop.context.analysis_state,actual_owner)
                    except ValueError as exc:
                        observation.update(raised_type=type(exc).__name__,raised_code=getattr(exc,"code",None),raised_message=str(exc))
                        continue
                    actual_records=[product for product in actual_products if product["basis_refs"][0]["result_path"]==["records"]]
                    observation.update(returned=True,records=deepcopy(actual_records),gaps=deepcopy(actual_gaps))
                    available_records.extend((actual_owner,product) for product in actual_records)
            selected_records=[(actual_owner,product) for actual_owner,product in available_records if product["id"]==rank_claim["id"]]
            assert len(selected_records)==1, "The selected ranking must be a real currently verified native product, not just a receipt ID."
            actual_owner,actual_rank=selected_records[0]
            assert actual_owner["id"]==rank_owner["id"] and actual_rank["value"]==rank_claim["value"]==expected_records
            assert actual_rank["basis_refs"]==rank_claim["basis_refs"]
            assert actual_rank["target"]["business_product"]==rank_claim["target"]["business_product"]
            assert actual_rank["scope"]["dataset"]==rank_claim["scope"]["dataset"]=="experiment"
            assert actual_rank["target"]["business_product"]["metrics"]==selected
            assert {k:v for k,v in actual_owner["arguments"].items() if k!="save_as"}=={k:v for k,v in args.items() if k!="save_as"}
            if actual_owner["arguments"].get("save_as"):
                assert case=="save" and actual_owner["id"]==writes[0]["id"] and actual_owner["arguments"]["save_as"]=="ranked"
            else:assert actual_owner["id"]==reads[0]["id"]
            assert rank_claim["id"] in set(req.get("claim_ids",[])+req.get("product_claim_ids",[]))
            assert req["id"] in next(t["requirement_ids"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==rank_claim["id"] and t.get("disposition")=="accepted")
            rank_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==rank_claim["id"] and t.get("disposition")=="accepted")
            assert rank_trace in answer["body"] and rank_claim["target"]["business_product"]["parameters"]==dict(params,topn_output="records")
            shown=table_rows(rank_trace)[0]
            assert shown[0]==selected and len(shown)==len(expected_records)+1
            for displayed,expected_row in zip(shown[1:],expected_records):
                assert displayed[selected.index("id")]==expected_row["id"]
                if "amount" in selected:assert Decimal(displayed[selected.index("amount")])==Decimal(str(expected_row["amount"]))
            assert ("升序" if ascending else "降序") in rank_trace and "请求前 "+str(n)+" 条记录" in rank_trace
            observation_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["observation"])
            observation_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==observation_claim["id"] and t.get("disposition")=="accepted")
            assert observation_trace in answer["body"] and has_record(observation_trace,{"源表记录数":4,"实际返回记录数":min(n,4)})
            number_claim=next(c for c in claims if c["basis_refs"][0]["result_path"]==["n"])
            number_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==number_claim["id"] and t.get("disposition")=="accepted")
            assert number_trace in answer["body"] and has_number(number_trace.split("\n\n",1)[0],"n",min(n,4))
            for claim in [rank_claim,observation_claim,number_claim]:
                owner=receipt_by_id[claim["basis_refs"][0]["receipt_id"]]
                assert claim["basis_refs"][0]["data_identities"]==owner["data_identities"]
                assert all(owner["arguments"].get(k)==v for k,v in {"name":"experiment","sort_by":"amount","n":n,"ascending":ascending,"columns":columns}.items())
    else:assert req["claim_ids"]==[]
    if case in {"save","operation_only"}:
        assert len(published_refs(answer,'effect'))==1 and "操作完成" in answer["body"]
        effect=next(e for e in answer["source_snapshot"]["effects"] if e["id"]==published_refs(answer,'effect')[0])
        assert effect["object"]["name"]=="ranked" and effect["object"]["identity"]["parent_version_ids"]==[effect["before"]["source_data_identities"]["experiment"]["version_id"]]
        write_receipt=writes[0]
        assert effect["receipt_id"]==write_receipt["id"] and write_receipt["arguments"]==args and effect["permission_scope"]=="current_task_dataset"
        assert effect["before"]["source_data_identities"]["experiment"]==write_receipt["data_identities"]["experiment"]
        effect_trace=next(t["rendered_text"] for t in answer["render_trace"] if t.get("kind")=="effect" and t.get("ref")==effect["id"] and t.get("disposition")=="accepted")
        assert effect_trace in answer["body"] and "ranked" in visible_text(effect_trace)
        if case=="save":assert all(owner["data_identities"]["experiment"]==effect["before"]["source_data_identities"]["experiment"] for owner in rank_owners)
        from data_agent.agent.context import use_agent_context
        context=manager.get(sid).context
        from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
        with use_agent_context(context):
            actual=context.workspace.get("ranked")
            assert actual["amount"].tolist()==[.423456789012345,.323456789012345]
            child_records=[{"id":"D","amount":.423456789012345},{"id":"C","amount":.323456789012345}]
            assert actual.to_dict("records")==child_records and context.workspace._publication_persisted_identity_matches("ranked",effect["object"]["identity"])
            if case=="save":assert values["records"]==child_records
            with context.bind_workspace_scope(WorkspaceScopeSnapshot(phase="synthesis",session_id=sid,allowed_datasets=frozenset())):
                stored=context.workspace._publication_top_n_result(args)
                assert [r["amount"] for r in stored["records"]]==[.423456789012345,.323456789012345]
                assert context.workspace.get("ranked") is None
    else:assert published_refs(answer,'effect')==[]
    assert any(m.get("answer_ref")==saved["answer_ref"] for m in refreshed["messages"])
    assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
    assert exported["status"]=="exported" and exported["format"]=="markdown"
    markdown_file=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert markdown_file.is_file()
    markdown_bytes=markdown_file.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
    assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
    assert answer["body"] in (cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    receipt=next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"]=="top_n")
    assert receipt["plan_id"] and receipt["step_id"].startswith("step_") and receipt["required_delivery_ids"]==[d["id"] for d in receipt["execution_deliveries"]]

    published_claim_owners=[{"claim_id":c["id"],"path":c["basis_refs"][0]["result_path"],"receipt_id":c["basis_refs"][0]["receipt_id"]} for c in claims]
    _s3_distribution_id_save("normal_topn_"+case,dict(case=case,raw_hex=data.hex(),ticket=ticket,args=args,specs=specs,events=events,answer=answer,saved=saved,refreshed=refreshed,top_receipts=top_receipts,published_claim_owners=published_claim_owners,owner_product_observations=owner_product_observations,execution_calls=execution_calls,execution_threads=execution_threads,request_threads=request_threads,md=exported,markdown_path=str(markdown_file),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=model is not auxiliary,auxiliary_calls=auxiliary.calls,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0))

@pytest.mark.parametrize("case",["classification_rf","regression_gbrt"])
def test_normal_app_ml_omitted_features_cv3_real_folds_plan_and_saved_products(engine,case):
    """One original trainer call; observers never train, predict or score a second time."""
    import io,math,inspect,hashlib
    import numpy as np
    import pandas as pd
    import sklearn.model_selection as selection
    import sklearn.model_selection._validation as validation
    import sklearn.ensemble as ensemble
    from functools import wraps
    from copy import deepcopy
    from data_agent.tools import ml
    from data_agent.tools.registry import registry
    from data_agent.agent.context import get_current_context,use_agent_context
    from data_agent.agent.publication.facts import load_execution_plan,load_receipt_result
    from data_agent.session.history import load_session,list_artifacts
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.tools.report import export_assistant_reply
    from tests.test_trusted_publication_native_families import _ml_frame
    from tests.support.rendered_text import has_number,has_pair,has_record,visible_text,table_rows
    from tests.test_trusted_publication_runtime import _s3_distribution_id_save
    _,cfg=engine;classification=case=="classification_rf"
    trainer="classification" if classification else "regression_analysis";method="rf" if classification else "gbrt"
    kind="classification" if classification else "regression"
    frame=_ml_frame(classification)
    content=("加载附件命名为experiment；用原rf分类方法训练target，让原算法自动选择可用数值特征，启用3折交叉验证；交付原随机按行留出指标、原3折分数与均值和总体标准差，保留原标签和全部验证限制，不作因果或未来外推。" if classification else
             "加载附件命名为experiment；用原gbrt回归方法训练target，让原算法自动选择可用数值特征，启用3折交叉验证；交付原随机按行留出指标、原3折分数与均值和总体标准差，并保留按行验证及外推限制。")
    train_args=dict(name="experiment",target_col="target",method=method,cv_folds=3)
    method_parameter="classification_method" if classification else "regression_method"
    specs=[dict(kind="fit",scope=dict(datasets=["experiment"],metrics=["target"],parameters={method_parameter:method,"cv_folds":3,"model_output":output})) for output in ["metrics","cv"]]
    script=_NativeProductModel(content,"experiment",trainer,deepcopy(train_args),deepcopy(specs))
    auxiliary=_NativeProductModel(content,"experiment",trainer,deepcopy(train_args),deepcopy(specs))
    estimator_class=ensemble.RandomForestClassifier if classification else ensemble.GradientBoostingRegressor
    original_trainer=registry.get(trainer).func;original_origin=ml._classification_training_origin
    split_calls=[];splitter_calls=[];fold_calls=[];predict_calls=[];precall=[];observed_models={}
    def checkpoint(stage,**fields):
        _s3_distribution_id_save("normal_ml_cv_auto_"+case+"_"+stage,dict(case=case,args=train_args,specs=specs,split_calls=split_calls,splitter_calls=splitter_calls,fold_calls=fold_calls,predict_calls=predict_calls,precall=precall,**fields))
    with pytest.MonkeyPatch.context() as spy:
        original_split=selection.train_test_split
        @wraps(original_split)
        def observe_split(*arrays,**options):
            returned=original_split(*arrays,**options)
            split_calls.append(dict(inputs=[np.asarray(v).tolist() for v in arrays],options=deepcopy(options),outputs=[np.asarray(v).tolist() for v in returned]))
            return returned
        spy.setattr(selection,"train_test_split",observe_split)
        original_check=validation.check_cv;check_signature=inspect.signature(original_check)
        @wraps(original_check)
        def observe_check_cv(*args,**kwargs):
            bound=check_signature.bind(*args,**kwargs);bound.apply_defaults()
            returned=original_check(*args,**kwargs)
            splitter_calls.append(dict(cv=bound.arguments["cv"],classifier=bound.arguments["classifier"],y=np.asarray(bound.arguments["y"]).tolist(),type=type(returned).__name__,n_splits=returned.n_splits,shuffle=returned.shuffle))
            return returned
        spy.setattr(validation,"check_cv",observe_check_cv)
        original_predict=estimator_class.predict
        @wraps(original_predict)
        def observe_predict(self,*args,**kwargs):
            returned=original_predict(self,*args,**kwargs)
            observed_models[id(self)]=self
            x=args[0] if args else kwargs["X"];context=get_current_context()
            predict_calls.append(dict(model_id=id(self),model_type=type(self).__name__,session_id=context.session_id if context is not None else None,input=np.asarray(x).tolist(),predictions=np.asarray(returned).tolist(),parameters=deepcopy(self.get_params(deep=False))))
            return returned
        spy.setattr(estimator_class,"predict",observe_predict)
        original_fold=validation._fit_and_score;fold_signature=inspect.signature(original_fold)
        @wraps(original_fold)
        def observe_fold(*args,**kwargs):
            bound=fold_signature.bind(*args,**kwargs);bound.apply_defaults();a=bound.arguments
            estimator=a["estimator"]
            item=dict(model_id=id(estimator),model_type=type(estimator).__name__,parameters=deepcopy(estimator.get_params(deep=False)),X=np.asarray(a["X"]).tolist(),y=np.asarray(a["y"]).tolist(),train=np.asarray(a["train"]).tolist(),test=np.asarray(a["test"]).tolist())
            fold_calls.append(item)
            returned=original_fold(*args,**kwargs)
            item["fit_error"]=returned.get("fit_error");item["actual_score"]=float(returned["test_scores"]["score"])
            return returned
        spy.setattr(validation,"_fit_and_score",observe_fold)
        original_execute=registry.execute
        @wraps(original_execute)
        def observe_execute(name,params):
            if name==trainer:
                context=get_current_context();plan=deepcopy(context.analysis_state.analysis_plan)
                registered=[];prefix="sessions/"+context.session_id+"/"
                for artifact in list_artifacts(context.session_id):
                    reference=str(artifact.get("path","")).replace("\\","/")
                    if artifact.get("type")!="analysis_plan" or not reference.startswith(prefix+"analysis_flow/"):continue
                    path=cfg.sessions_resolved/context.session_id/reference[len(prefix):]
                    raw_bytes=path.read_bytes();candidate=json.loads(raw_bytes)
                    if candidate.get("id")==plan.get("id") and candidate.get("plan_sha256")==plan.get("plan_sha256"):
                        registered.append(dict(artifact=deepcopy(artifact),path=str(path),bytes_hex=raw_bytes.hex(),raw_sha256=hashlib.sha256(raw_bytes).hexdigest(),plan=candidate))
                precall.append(dict(session_id=context.session_id,arguments=deepcopy(params),plan=plan,registered=registered,prior_receipt_ids=[r["id"] for r in context.analysis_state.tool_receipts]))
            return original_execute(name,params)
        spy.setattr(registry,"execute",observe_execute)
        manager=AgentManager(client_factory=lambda **kwargs:script,auxiliary_client_factory=lambda:auxiliary)
        app=create_app();app.config["agent_manager"]=manager;sid="s3_ml_cv_auto_"+case
        data=frame.to_csv(index=False).encode("utf-8")
        with app.test_client() as http:
            ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"experiment.csv")},content_type="multipart/form-data").get_json()
            assert ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest();script.ticket=ticket
            response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]})
            events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
            checkpoint("http",raw_hex=data.hex(),ticket=ticket,events=events,response_status=response.status_code,session_dir=str(cfg.sessions_resolved/sid))
            ends=[value for event,value in events if event=="turn_end"]
            assert response.status_code==200 and not any(event=="error" for event,value in events)
            assert len(ends)==1 and ends[0]["status"]=="completed",events
            refreshed=http.get("/api/sessions/"+sid).get_json()
        saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"]);loop=manager.get(sid)
        checkpoint("saved",answer=answer,saved=saved,refreshed=refreshed)
        assert answer["body"]==saved["content"]==ends[0]["reply_content"]
        assert saved["answer_ref"]["answer_id"]==answer["answer_id"] and answer["audit_status"]=="reviewed"
        assert loop.client is script and loop.auxiliary_llm_client is auxiliary and script is not auxiliary
        assert len(auxiliary.audit_requests)==1 and not script.audit_requests
        assert [name for name in script.calls if name!="tool_search"]==["start_analysis",trainer]
        assert registry.get(trainer).func is original_trainer and ml._classification_training_origin is original_origin
        assert len(precall)==1 and precall[0]["session_id"]==sid and precall[0]["arguments"]==train_args and "features" not in precall[0]["arguments"]
        receipts=[r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]==trainer];assert len(receipts)==1
        receipt=receipts[0];assert receipt["id"] not in precall[0]["prior_receipt_ids"] and receipt["arguments"]==train_args
        assert "features" not in receipt["arguments"] and precall[0]["registered"]
        for registered in precall[0]["registered"]:
            assert "sha256:"+registered["raw_sha256"]==registered["artifact"]["sha256"]
            assert registered["plan"]["id"]==receipt["plan_id"] and registered["plan"]["plan_sha256"]==receipt["plan_sha256"]
            step=next(s for s in registered["plan"]["method_plan"] if s["step_id"]==receipt["step_id"])
            assert step["method"]==trainer and step["method_parameters"]==train_args and "features" not in step["method_parameters"]
        with use_agent_context(loop.context):
            _,loaded_receipt,raw,binding=load_receipt_result(session_id=sid,receipt_id=receipt["id"])
            loaded_plan=load_execution_plan(loop.context,receipt)
        checkpoint("raw",receipt=receipt,raw=raw,binding=binding,loaded_plan=loaded_plan)
        assert loaded_receipt==receipt and loaded_plan["id"]==receipt["plan_id"] and loaded_plan["plan_sha256"]==receipt["plan_sha256"]
        assert raw["requested_method"]==method and raw["method"]==estimator_class.__name__ and raw["feature_cols"]==["x","z"]
        assert raw["data_identity"]==receipt["data_identities"]["experiment"]==binding["data_identities"]["experiment"]
        assert any(origin.get("file_sha256")==ticket["sha256"] for origin in raw["data_identity"].get("source_origins",[]))
        source=pd.read_csv(io.BytesIO(data));X=source[["x","z"]].to_numpy(dtype=float)
        y=np.asarray([0 if value==2 else 1 for value in source["target"]]) if classification else source["target"].to_numpy(dtype=float)
        assert source.select_dtypes(include=[np.number]).columns.tolist()==["x","z","target"]
        if classification:assert set(source["target"])=={2,3} and raw["label_mapping"]==[{"encoded":0,"label":2},{"encoded":1,"label":3}] and raw["positive_class"]==3
        permutation=np.random.RandomState(42).permutation(40);test=permutation[:8];train=permutation[8:]
        assert len(split_calls)==1 and split_calls[0]["options"]=={"test_size":.2,"random_state":42}
        for actual,expected in zip(split_calls[0]["inputs"],[X,y]):assert np.array_equal(np.asarray(actual),expected)
        for actual,expected in zip(split_calls[0]["outputs"],[X[train],X[test],y[train],y[test]]):assert np.array_equal(np.asarray(actual),expected)
        assert len(splitter_calls)==1 and splitter_calls[0]==dict(cv=3,classifier=classification,y=y.tolist(),type="StratifiedKFold" if classification else "KFold",n_splits=3,shuffle=False)
        expected_tests=[list(range(14)),list(range(14,27)),list(range(27,40))]
        assert len(fold_calls)==3 and [record["test"] for record in fold_calls]==expected_tests
        assert sorted(index for record in fold_calls for index in record["test"])==list(range(40))
        expected_scores=[];fold_ids=[]
        for fold_number,(fold,expected_test) in enumerate(zip(fold_calls,expected_tests)):
            expected_train=[i for i in range(40) if i not in expected_test]
            assert fold["train"]==expected_train and fold["fit_error"] is None and fold["model_type"]==estimator_class.__name__
            assert np.array_equal(np.asarray(fold["X"]),X) and np.array_equal(np.asarray(fold["y"]),y)
            assert fold["parameters"]["random_state"]==42 and fold["parameters"]["n_estimators"]==100
            predictions=[r for r in predict_calls if r["model_id"]==fold["model_id"]]
            assert len(predictions)==1 and predictions[0]["session_id"]==sid
            prediction=predictions[0];assert np.array_equal(np.asarray(prediction["input"]),X[expected_test])
            truth=y[expected_test].tolist();pred=prediction["predictions"];assert len(pred)==len(truth)
            if classification:
                assert [truth.count(0),truth.count(1)]==[[7,7],[7,6],[6,7]][fold_number]
                assert set(pred).issubset({0,1})
                value=sum(t==p for t,p in zip(truth,pred))/len(truth)
            else:
                mean=sum(truth)/len(truth);sst=sum((t-mean)**2 for t in truth);assert sst>0
                value=1-sum((t-p)**2 for t,p in zip(truth,pred))/sst
            assert math.isclose(fold["actual_score"],value,rel_tol=0,abs_tol=1e-12)
            expected_scores.append(value);fold_ids.append(fold["model_id"])
        assert len(set(fold_ids))==3 and len(predict_calls)==4
        heldout=[r for r in predict_calls if r["model_id"] not in fold_ids];assert len(heldout)==1
        heldout=heldout[0];assert heldout["session_id"]==sid and np.array_equal(np.asarray(heldout["input"]),X[test])
        actual_model=observed_models[heldout["model_id"]]
        assert type(actual_model) is estimator_class and actual_model.get_params(deep=False)["random_state"]==42 and actual_model.get_params(deep=False)["n_estimators"]==100
        keys=[key for key,model in ml._trained_models.items() if model is actual_model];assert len(keys)==1
        metadata=ml._trained_model_metadata[keys[0]]
        assert metadata["kind"]==kind and metadata["target_col"]=="target" and metadata["feature_cols"]==["x","z"] and metadata["data_identity"]==raw["data_identity"]
        assert raw["evaluation"]==dict(y_true=y[test].tolist(),y_pred=heldout["predictions"]) and raw["train_size"]==32 and raw["test_size"]==8
        assert raw["validation"]==dict(scheme="random_holdout",random_state=42,test_fraction=.2,stratified=False,split_unit="row",time_aware=False,source_rows=40,effective_rows=40,excluded_missing_rows=0)
        truth=raw["evaluation"]["y_true"];pred=heldout["predictions"]
        if classification:
            matrix=[[sum(t==i and p==j for t,p in zip(truth,pred)) for j in range(2)] for i in range(2)]
            precisions=[];recalls=[];f1s=[];expected_classes=[]
            for i,label in enumerate([2,3]):
                support=sum(matrix[i]);positive=sum(row[i] for row in matrix);tp=matrix[i][i]
                precision=tp/positive if positive else 0.;recall=tp/support if support else 0.;f1=2*precision*recall/(precision+recall) if precision+recall else 0.
                precisions.append(precision);recalls.append(recall);f1s.append(f1)
                expected_classes.append(dict(encoded=i,label=label,precision=round(precision,4),recall=round(recall,4),f1=round(f1,4),support=support))
            expected_metrics=dict(accuracy=round(sum(t==p for t,p in zip(truth,pred))/8,4),f1_macro=round(sum(f1s)/2,4),precision_macro=round(sum(precisions)/2,4),recall_macro=round(sum(recalls)/2,4),f1=round(f1s[1],4),precision=round(precisions[1],4),recall=round(recalls[1],4))
            assert raw["class_metrics"]==expected_classes and raw["confusion_matrix"]==matrix and actual_model.classes_.tolist()==[0,1]
        else:
            mean=sum(truth)/8;sse=sum((t-p)**2 for t,p in zip(truth,pred));sst=sum((t-mean)**2 for t in truth)
            expected_metrics=dict(r2=round(1-sse/sst,4),rmse=round(math.sqrt(sse/8),4),mae=round(sum(abs(t-p) for t,p in zip(truth,pred))/8,4))
        assert raw["metrics"]==expected_metrics
        cv=raw["cv"];mean=sum(expected_scores)/3;std=math.sqrt(sum((value-mean)**2 for value in expected_scores)/3)
        assert cv["folds"]==3 and len(cv["scores"])==3 and cv["scheme"]==("stratified_kfold_without_shuffle" if classification else "kfold_without_shuffle") and cv["scoring"]==("accuracy" if classification else "r2")
        assert all(math.isclose(actual,expected,rel_tol=0,abs_tol=1e-12) for actual,expected in zip(cv["scores"],expected_scores))
        assert cv["mean"]==round(mean,4) and cv["std"]==round(std,4)
        assert answer["requirement_outcomes"][0]["status"]=="answered",answer["requirement_outcomes"]
        requirement=answer["source_snapshot"]["requirements"][0];selected=published_refs(answer,"claim")
        actual_products=[c for c in answer["source_snapshot"]["claims"] if c["id"] in selected and c["basis_refs"][0]["tool_name"]==trainer and c["basis_refs"][0]["result_path"] in [["metrics"],["cv"]]]
        assert {c["basis_refs"][0]["result_path"][0] for c in actual_products}=={"metrics","cv"}
        visible_products=[]
        for claim in actual_products:
            path=claim["basis_refs"][0]["result_path"][0]
            assert claim["basis_refs"][0]["receipt_id"]==receipt["id"] and claim["basis_refs"][0]["data_identities"]==receipt["data_identities"]
            assert claim["id"] in set(requirement.get("claim_ids",[]))|set(requirement.get("product_claim_ids",[]))
            assert claim["target"]["business_product"]["kind"]=="fit" and claim["target"]["business_product"]["parameters"]=={method_parameter:method,"cv_folds":3,"model_algorithm":estimator_class.__name__,"model_output":path}
            assert claim["value"]==raw[path]
            traces=[t for t in answer["render_trace"] if t.get("kind")=="claim" and t.get("ref")==claim["id"] and t.get("disposition")=="accepted"]
            assert traces
            for trace in traces:
                text=trace["rendered_text"];assert answer["body"][trace["start"]:trace["end"]]==text and requirement["id"] in trace["requirement_ids"]
                if path=="metrics":
                    for label,value in expected_metrics.items():assert has_number(text,label,value)
                else:
                    for label,value in [("folds",3),("mean",cv["mean"]),("std",cv["std"])]:assert has_number(text,label,value)
                    assert has_pair(text,"scheme",cv["scheme"]) and has_pair(text,"scoring",cv["scoring"])
                    scores=text.split("\n\nscores\n\n",1)[1];shown=table_rows(scores)[0]
                    assert len(shown)==4
                    for ordinal,value in enumerate(cv["scores"],1):assert has_record(scores,{"序号":ordinal,"原值":value})
                assert "random_holdout" in visible_text(text) and "非时间验证" in visible_text(text)
                visible_products.append(dict(id=claim["id"],trace=trace))
        assert any(m.get("answer_ref")==saved["answer_ref"] and m["content"]==answer["body"] for m in refreshed["messages"])
        with use_agent_context(loop.context):exported=export_assistant_reply(sid,answer["body"],"md")
        assert exported["status"]=="exported" and exported["format"]=="markdown"
        markdown=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1];assert markdown.is_file()
        markdown_bytes=markdown.read_bytes();markdown_text=markdown_bytes.decode("utf-8")
        assert answer["body"].replace("\r\n","\n") in markdown_text.replace("\r\n","\n") and answer["answer_id"] in markdown_text
        checkpoint("complete",raw_hex=data.hex(),ticket=ticket,events=events,answer=answer,saved=saved,refreshed=refreshed,receipt=receipt,raw=raw,binding=binding,model_metadata={key:deepcopy(value) for key,value in metadata.items() if not key.startswith("_")},expected_scores=expected_scores,expected_metrics=expected_metrics,visible_products=visible_products,md=exported,markdown_path=str(markdown),markdown_bytes=len(markdown_bytes),markdown_sha256=hashlib.sha256(markdown_bytes).hexdigest(),independent_main_auxiliary=script is not auxiliary,auxiliary_audit_requests=auxiliary.audit_requests,session_dir=str(cfg.sessions_resolved/sid),provider_calls=0)

