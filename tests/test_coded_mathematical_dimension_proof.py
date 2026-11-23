"""C15 original-code use through real sources, methods and native interfaces.

Queue only until the root integrates and freezes; no synthetic model result,
training receipt, permission decision or original cleaning card is installed.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.native_method_cases import _ml_frame
from tests.support.publication_runtime import kernel_request_frame, native_operation_request, native_tool_receipt
from data_agent.agent.artifact_refs import (
    CodedMathematicalDimensionUse, current_field_decisions, declared_field_question,
    normalize_declared_field_uses,
)
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.turns import admit_native_call
from data_agent.llm.client import ToolCall
from data_agent.tools.registry import registry


CLASS_ARGS = {'name':'experiment','target_col':'target','features':'x,z','method':'rf'}
SHAP_ARGS = {'name':'experiment','target_col':'target','model_kind':'classification'}
GROUP_ARGS = {'name':'experiment','mode':'sensitivity','metric':'amount','dimension':'group','dim_value':'1','change_pct':10}
REQUESTS = {
    'classification':'读取上传数据为experiment，按target原标签2/3训练分类，公开完整标签映射、排序末类正类约定及实际随机留出指标；不赋予业务好坏或未来效果。',
    'shap':'读取上传数据为experiment，以target原标签2/3/4训练rf分类，报告当前模型各原类别及总体SHAP；单输出或未解释类别保持未知，不作因果或未来验证。',
    'sensitivity':'读取上传数据为experiment，按数值group分组，仅对原字面组1的amount作+10%乘法算术情景，保留基线及全部分组，不赋予业务分配或因果意义。',
}


@pytest.fixture(autouse=True)
def isolated_original_model_cache(monkeypatch):
    from data_agent.tools import ml
    monkeypatch.setattr(ml,'_trained_models',{})
    monkeypatch.setattr(ml,'_trained_model_metadata',{})


def _records(loop):
    return confirmation_runtime.confirmation_service(loop)._store(loop.session_id).load_records()


def _source(engine, family, frame=None, content=None, *, return_input=False):
    loop,cfg=engine
    if frame is None:
        frame=(pd.DataFrame({'group':[1,2],'amount':[100.,200.]}) if family=='sensitivity'
               else _ml_frame(True,labels=(2,3,4) if family=='shap' else (2,3)))
    source=cfg.workspace_resolved/'inbox'/'original-coded-input.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(frame.to_csv(index=False).encode('utf-8'))
    native_operation_request(loop,'读取original-coded-input.csv为experiment，保留原编码。',['load_data'])
    from tests.support.execution_authorization import authorize_existing_request
    authorize_existing_request(loop,permitted='all',proposed=[ToolCall('authored-input','load_data',{'source':str(source),'name':'experiment'})],files=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}])
    receipt,result=native_tool_receipt(loop,'registry','load_data',{'source':str(source),'name':'experiment'})
    assert receipt and result['status']=='loaded',result
    native_operation_request(loop,content or REQUESTS[family],['start_analysis','classification','shap_analysis','what_if_simulation'])
    receipt,result=native_tool_receipt(loop,'registry','start_analysis',{'datasets':['experiment']})
    assert receipt and result['status']=='started',result
    return (loop,frame.copy(deep=True)) if return_input else loop


def _prepared(engine, family, *, retain_input=False):
    prepared=_source(engine,family,return_input=retain_input)
    loop,original_input=prepared if retain_input else (prepared,None)
    if family=='shap':
        receipt,result=native_tool_receipt(loop,'registry','classification',dict(CLASS_ARGS))
        assert receipt and 'error' not in result,result
    return (loop,original_input) if retain_input else loop


def _method(family):
    return ({'classification':('classification',CLASS_ARGS),'shap':('shap_analysis',SHAP_ARGS),
             'sensitivity':('what_if_simulation',GROUP_ARGS)})[family]


def _admit(loop, family):
    name,args=_method(family);args=dict(args)
    frame=kernel_request_frame(loop,[name]);definition=registry.get(name)
    admitted=admit_native_call(loop,frame,ToolCall('original_code_proof',name,args),definition,args)
    assert admitted['method']==definition.name and admitted['method_parameters']==definition.effective_arguments(args),admitted
    raw=definition.input_fields(loop.context,args)
    proofs=[atom for values in raw['experiment'].values() for atom in values
            if type(atom) is CodedMathematicalDimensionUse]
    assert len(proofs)==1,raw
    return definition,args,raw,current_field_decisions(loop.context.analysis_state,['experiment']),proofs[0]


def _question(loop, definition, args, raw, decisions):
    return declared_field_question(loop.context.analysis_state,normalize_declared_field_uses(raw),
        tool_name=definition.name,decisions=decisions,declared_uses=raw,context=loop.context,
        arguments=args,guarded_scope=loop.context.workspace_scope,producer=definition.input_fields)


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('labels',[(2,3),(2,3,4)])
def test_real_classification_preserves_original_label_mapping_and_metrics_without_business_confirmation(engine,route,labels):
    loop=_source(engine,'classification',_ml_frame(True,labels=labels),
                 content=f'按target原标签{list(labels)}以rf训练分类，报告原映射及随机留出指标；不赋予业务好坏。')
    originals={Path(r['artifact_path']):Path(r['artifact_path']).read_bytes() for r in loop.context.analysis_state.cleaning_logs}
    receipt,result=native_tool_receipt(loop,route,'classification',dict(CLASS_ARGS))
    assert receipt and 'error' not in result,result
    assert result['label_mapping']==[{'encoded':i,'label':label} for i,label in enumerate(labels)]
    assert result['positive_class']==(3 if len(labels)==2 else None)
    assert [row['label'] for row in result['class_metrics']]==list(labels)
    truth=result['evaluation']['y_true'];pred=result['evaluation']['y_pred']
    assert result['metrics']['accuracy']==round(sum(t==p for t,p in zip(truth,pred))/len(truth),4)
    assert result['claim_ceiling']=='predictive_holdout_only'
    assert not _records(loop)
    assert all(path.read_bytes()==raw for path,raw in originals.items())


@pytest.mark.parametrize('route',['direct','registry','automatic'])
def test_shap_uses_actual_current_cached_model_and_original_training_receipt_for_all_three_labels(engine,route):
    from data_agent.tools import ml
    loop=_source(engine,'shap')
    training,trained=native_tool_receipt(loop,route,'classification',dict(CLASS_ARGS))
    assert training and trained['label_mapping']==[{'encoded':i,'label':i+2} for i in range(3)],trained
    definition,args,raw,decisions,proof=_admit(loop,'shap')
    assert _question(loop,definition,args,raw,decisions) is None
    key=ml._model_key('experiment','classification','target')
    origin=ml._classification_training_origin(loop.context,key,ml._trained_models[key],ml._trained_model_metadata[key])
    assert origin and origin['training_receipt_id']==training
    training_record=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==training)
    assert origin['training_detail_ref']==training_record['detail_ref']
    assert origin['training_result_sha256']==training_record['structured_result_sha256']
    assert origin['model_object_identity']==id(ml._trained_models[key])
    assert origin['encoded_model_classes']==[0,1,2]
    assert proof.purpose=='current_model_class_labels'
    receipt,result=native_tool_receipt(loop,route,'shap_analysis',dict(SHAP_ARGS))
    assert receipt and 'error' not in result,result
    assert [r['label'] for r in result['per_class_importance']]==[2,3,4]
    assert result['aggregation']=='equal_weight_mean_across_classes'
    assert result['model_identity']['label_mapping']==trained['label_mapping']
    assert result['model_identity']['model_key']==key
    vectors=[{r['feature']:r['mean_abs_shap'] for r in entry['importance']} for entry in result['per_class_importance']]
    assert all(abs(row['mean_abs_shap']-sum(v[row['feature']] for v in vectors)/3)<=1.000001e-6
               for row in result['shap_importance'])
    assert result['claim_ceiling']=='associational' and not _records(loop)


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('zero_reverse',[False,True])
def test_numeric_literal_group_keeps_original_arithmetic_and_zero_unknown(engine,route,zero_reverse):
    frame=pd.DataFrame({'group':[1,2],'amount':[100.,-100.] if zero_reverse else [100.,200.]})
    loop=_source(engine,'sensitivity',frame,
        content=('对group全部原数值分组按总量零到100反推比例，不可确定的比例及分组变化保留未知。'
                 if zero_reverse else REQUESTS['sensitivity']))
    args=({'name':'experiment','mode':'sensitivity','metric':'amount','dimension':'group','target_value':'100'}
          if zero_reverse else dict(GROUP_ARGS))
    receipt,result=native_tool_receipt(loop,route,'what_if_simulation',args)
    assert receipt and 'error' not in result,result
    assert [r['dimension_value'] for r in result['breakdown']]==['1','2']
    assert result['claim_ceiling']=='arithmetic_scenario'
    if zero_reverse:
        assert result['status']=='limited' and result['required_total_pct'] is None
        assert all(r['required_change'] is None for r in result['breakdown'])
    else:
        assert result['baseline']['total']==300 and result['projected']['total']==310
        assert [r['change'] for r in result['breakdown']]==pytest.approx([10,0])
    assert not _records(loop)


@pytest.mark.parametrize('family',['classification','shap','sensitivity'])
@pytest.mark.parametrize('extra',['dimension','unknown'])
def test_same_column_ordinary_or_unknown_use_stays_on_original_card(engine,family,extra):
    loop=_prepared(engine,family)
    definition,args,raw,decisions,proof=_admit(loop,family)
    raw['experiment'][proof.column].add(extra)
    question=_question(loop,definition,args,raw,decisions)
    assert question and question['risk_fields']==[proof.column]
    assert not _records(loop)


@pytest.mark.parametrize('family',['classification','shap','sensitivity'])
@pytest.mark.parametrize('route',['direct','registry','automatic'])
def test_other_real_typed_risk_still_suspends_before_any_new_method_receipt(engine,family,route):
    from data_agent.tools.data_io import _record_trust_workflow
    loop,original_input=_prepared(engine,family,retain_input=True);name,args=_method(family)
    column='group' if family=='sensitivity' else 'target'
    if family=='shap':
        # Classification legitimately finished its task and left synthesis.
        # Use original native admission/guard to establish the real pending
        # SHAP read domain, without executing SHAP, retraining or granting a
        # synthetic scope. Only then may the original producer bind a risk.
        before_admission=[r['id'] for r in loop.context.analysis_state.tool_receipts]
        _admit(loop,family)
        assert [r['id'] for r in loop.context.analysis_state.tool_receipts]==before_admission
        assert loop.context.workspace_scope.phase=='execution'
        assert 'experiment' in loop.context.workspace_scope.allowed_datasets
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,
        dataset='experiment',df=original_input,applied=[],
        needs_confirm=[{'column':column,'suggested_type':'ambiguous_numeric','reason':'Typed original risk; prose grants no policy.'}],
        quality={},interpretation_data={},detail_path='')
    original_risk=next(r for r in reversed(loop.context.analysis_state.cleaning_logs) if r['dataset']=='experiment')
    assert original_risk['source_binding']
    assert original_risk['source_binding']['data_identity']==loop.context.workspace._publication_data_identity('experiment')
    actual_risks=current_field_decisions(loop.context.analysis_state,['experiment'])
    assert any(r['record_id']==original_risk['id'] and r['column']==column
               and r['suggested_type']=='ambiguous_numeric' for r in actual_risks)
    before=[r['id'] for r in loop.context.analysis_state.tool_receipts]
    receipt,result=native_tool_receipt(loop,route,name,dict(args))
    assert not receipt and result['status']=='suspended',result
    assert [r['id'] for r in loop.context.analysis_state.tool_receipts]==before
    records=_records(loop);assert len(records)==1
    record=next(iter(records.values()))
    assert record.response is None and record.resolution_params['host_risk_fields']==[column]


@pytest.mark.parametrize('family',['classification','shap','sensitivity'])
def test_seal_binds_coded_use_purpose_column_and_original_producer(engine,family):
    loop=_prepared(engine,family)
    definition,args,raw,decisions,proof=_admit(loop,family)
    assert _question(loop,definition,args,raw,decisions) is None
    other='current_model_class_labels' if proof.purpose!='current_model_class_labels' else 'encoded_classification_labels'
    for forged in (replace(proof,purpose=other),replace(proof,column='not_the_original'),replace(proof,binding_json='[]')):
        with pytest.raises(ContractError) as refused:
            normalize_declared_field_uses({'experiment':{forged.column:{forged}}})
        assert refused.value.code=='producer_field_contract'
    foreign=registry.get('regression_analysis' if family=='classification' else 'classification').input_fields
    question=declared_field_question(loop.context.analysis_state,normalize_declared_field_uses(raw),
        tool_name=definition.name,decisions=decisions,declared_uses=raw,context=loop.context,
        arguments=args,guarded_scope=loop.context.workspace_scope,producer=foreign)
    assert question and proof.column in question['risk_fields']


@pytest.mark.parametrize('family',['classification','shap','sensitivity'])
def test_actual_parameter_or_c14_read_revocation_cannot_reuse_old_coded_proof(engine,family,monkeypatch):
    loop=_prepared(engine,family)
    definition,args,raw,decisions,proof=_admit(loop,family)
    changed=dict(args,**({'cv_folds':0} if family=='classification' else
                          {'model_kind':'auto'} if family=='shap' else {'change_pct':20}))
    assert _question(loop,definition,changed,raw,decisions) is not None
    from tests.support.workspace_scope import authorize_scope
    native_operation_request(loop,'仅咨询方法；此请求不读取任何数据。',['ask_user_question'])
    authorize_scope(loop,datasets=())
    assert loop.context.workspace_scope.allowed_datasets==frozenset()
    def no_source_rows(*a,**kw):
        raise AssertionError('A genuinely revoked mathematical proof must not read source rows.')
    monkeypatch.setattr(type(loop.context.workspace),'get',no_source_rows)
    assert _question(loop,definition,args,raw,decisions) is not None


@pytest.mark.parametrize('family',['classification','shap','sensitivity'])
@pytest.mark.parametrize('fault',['source_version','original_risk_sha'])
def test_coded_proof_rechecks_real_source_and_original_risk_artifact(engine,family,fault,monkeypatch):
    loop=_prepared(engine,family)
    definition,args,raw,decisions,proof=_admit(loop,family)
    if fault=='source_version':
        from tests.support.publication_inputs import read_original_frame
        from tests.support.source_units import external_source_write
        from data_agent.session.workspace import _read_persisted_snapshot
        frame=read_original_frame(loop,'experiment')
        previous=loop.context.workspace._publication_data_identity('experiment')
        frame['amount' if family=='sensitivity' else 'x']+=1
        external_source_write(loop,'experiment',frame)
        assert _read_persisted_snapshot(loop.session_id,'experiment')[0]['data_identity']!=previous
        def no_changed_source(*a,**kw):
            raise AssertionError('An old coded proof must not read changed source rows.')
        monkeypatch.setattr(type(loop.context.workspace),'get',no_changed_source)
    else:
        record=next(r for r in loop.context.analysis_state.cleaning_logs if r['dataset']=='experiment')
        path=Path(record['artifact_path']);original=path.read_bytes();stat=path.stat()
        changed=original.replace(b'category_maybe',b'category_maybE',1)
        assert changed!=original and len(changed)==len(original)
        path.write_bytes(changed);os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        assert hashlib.sha256(changed).hexdigest()!=record['source_binding']['artifact_sha256']
    assert _question(loop,definition,args,raw,decisions) is not None
    assert not _records(loop)


@pytest.mark.parametrize('fault',['mapping','cached_object','training_file','classes'])
def test_shap_does_not_derive_current_model_classes_from_dataset_or_corrupt_origin(engine,fault,monkeypatch):
    from data_agent.tools import ml
    loop=_prepared(engine,'shap')
    definition,args,raw,decisions,proof=_admit(loop,'shap')
    key=ml._model_key('experiment','classification','target')
    metadata=ml._trained_model_metadata[key]
    if fault=='mapping':
        metadata['label_mapping']=deepcopy(metadata['label_mapping']);metadata['label_mapping'][0]['label']=777
    elif fault=='cached_object':
        ml._trained_models[key]=deepcopy(ml._trained_models[key])
    elif fault=='classes':
        model=ml._trained_models[key];model.classes_=model.classes_[::-1].copy()
    else:
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='classification')
        from data_agent.config import get_config
        path=get_config().sessions_resolved/loop.session_id/receipt['detail_ref']['path']
        original=path.read_bytes();changed=original.replace(b'"supported"',b'"unproven"',1)
        assert changed!=original;path.write_bytes(changed)
    assert _question(loop,definition,args,raw,decisions) is not None
    fresh=definition.input_fields(loop.context,dict(args))
    assert not any(type(atom) is CodedMathematicalDimensionUse
                   for values in fresh['experiment'].values() for atom in values)
    if fault=='cached_object':
        # Finish the original substituted-object negative above before testing
        # the related real-new-object/missing-receipt chronology on this node.
        # Restore only that injected cache copy to its real retained estimator.
        ml._trained_models[key]=metadata['_model_object']
        _check_repeated_real_training_without_its_new_receipt(loop,monkeypatch)


def test_cold_shap_without_actual_model_keeps_original_missing_model_rejection(engine):
    loop=_source(engine,'shap')
    receipt,result=native_tool_receipt(loop,'registry','shap_analysis',dict(SHAP_ARGS))
    assert not receipt and result['error_type']=='missing_current_model',result
    assert not _records(loop)


def _check_repeated_real_training_without_its_new_receipt(loop,monkeypatch):
    from data_agent.tools import ml
    from data_agent.config import get_config
    state=loop.context.analysis_state
    key=ml._model_key('experiment','classification','target')
    old_model=ml._trained_models[key]
    old_metadata=ml._trained_model_metadata[key]
    old_receipt=next(r for r in state.tool_receipts if r['tool_name']=='classification')
    old_detail=get_config().sessions_resolved/loop.session_id/old_receipt['detail_ref']['path']
    old_bytes=old_detail.read_bytes()
    assert ml._classification_training_origin(loop.context,key,old_model,old_metadata)['training_receipt_id']==old_receipt['id']
    native_operation_request(loop,
        '对同一experiment再次按原target标签2/3/4、相同x,z和rf参数实际重训分类；只报告本次真实结果。',
        ['start_analysis','classification'])
    started,result=native_tool_receipt(loop,'registry','start_analysis',{'datasets':['experiment']})
    assert started and result['status']=='started',result
    before={r['id'] for r in state.tool_receipts}
    original_add=state.add_tool_receipt
    def fail_original_receipt_store(receipt):
        if receipt.get('tool_name')=='classification':
            raise OSError('Injected original classification receipt persistence failure.')
        return original_add(receipt)
    monkeypatch.setattr(state,'add_tool_receipt',fail_original_receipt_store)
    receipt,result=native_tool_receipt(loop,'registry','classification',dict(CLASS_ARGS))
    assert not receipt and result['error_type']=='receipt_persistence',result
    assert {r['id'] for r in state.tool_receipts}==before
    new_model=ml._trained_models[key];new_metadata=ml._trained_model_metadata[key]
    assert new_model is not old_model and new_metadata['_model_object'] is new_model
    assert new_metadata['training_result_sha256']==old_metadata['training_result_sha256']
    checkpoint=new_metadata['_training_receipt_checkpoint']
    assert checkpoint['session_id']==loop.session_id and set(checkpoint['receipt_ids'])==before
    assert old_receipt['id'] in checkpoint['receipt_ids'] and old_detail.read_bytes()==old_bytes
    # Do not resume the failed tool session. Read-only ownership checks alone
    # show that the new real model cannot borrow the prior durable result.
    assert ml._classification_training_origin(loop.context,key,new_model,new_metadata) is None
    fresh=registry.get('shap_analysis').input_fields(loop.context,dict(SHAP_ARGS))
    assert not any(type(atom) is CodedMathematicalDimensionUse
                   for values in fresh['experiment'].values() for atom in values)
    assert not _records(loop)


def test_original_sensitivity_rejects_ambiguous_or_nonmatching_literal_groups_without_new_mapping(engine):
    from data_agent.tools.simulation import _sensitivity
    numeric=pd.DataFrame({'group':[1,2],'amount':[100.,200.]})
    result=json.loads(_sensitivity(numeric,'experiment','amount','group',10,'','1.0'))
    assert result['error']=='dim_value 没有唯一实际维度匹配'
    ambiguous=pd.DataFrame({'group':[1,'1'],'amount':[100.,200.]})
    result=json.loads(_sensitivity(ambiguous,'experiment','amount','group',10,'','1'))
    assert result['error']=='维度字符串身份存在歧义'
