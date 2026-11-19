"""Publication of trained models, held-out metrics, explanations, and original cross-validation."""

import json
import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    upload_csv,
)
from tests.test_trusted_publication_semantics import engine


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
    from tests.support.native_method_cases import _ml_frame
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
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
        app = app_with_manager(manager)
        data=frame.to_csv(index=False).encode("utf-8");sid="s3_ml_"+case
        with app.test_client() as http:
            ticket=upload_csv(http, data, "experiment.csv")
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
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.web.agent_manager import AgentManager
    from data_agent.tools.report import export_assistant_reply
    from tests.support.native_method_cases import _ml_frame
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
        app = app_with_manager(manager)
        sid="s3_ml_cv_auto_"+case
        data=frame.to_csv(index=False).encode("utf-8")
        with app.test_client() as http:
            ticket=upload_csv(http, data, "experiment.csv")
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
