"""Existing operation shapes and declared input normalization; no effects or grants."""
from data_agent.agent.publication.contracts import ContractError, encode, digest
import json

DATASET_OPERATIONS=frozenset({"derive_features","derive_field","clean_data","apply_type_conversion","transform_data","top_n","synthesize_time_series"})




INPUT_OPERATIONS=frozenset({'load_data','reload_data','load_sql'})

BUSINESS_OPERATIONS=frozenset({'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source','propose_hypotheses'})

PROGRAM_OPERATIONS=frozenset({'run_python'})
RECORD_OPERATIONS={'record_data_requirement':('data_requirement','requirement_id'),
    'record_analysis_spec':('analysis_spec','analysis_spec_id'),
    'record_evidence_record':('evidence_record','evidence_id')}

OPERATION_TOOLS=DATASET_OPERATIONS | INPUT_OPERATIONS | BUSINESS_OPERATIONS | PROGRAM_OPERATIONS | RECORD_OPERATIONS.keys()

def operation_requested(action,arguments):
    return action in OPERATION_TOOLS and (action not in {"top_n","synthesize_time_series"} or bool(arguments.get("save_as")))

def direct_operation(action,arguments):
    """Non-dataset operations retain their own permission and effect authority."""
    return (action not in DATASET_OPERATIONS and not (action in PROGRAM_OPERATIONS and arguments.get('inputs'))
            and operation_requested(action,arguments))

def operation_spec(action,arguments):
    from data_agent.tools.registry import registry
    tool=registry.get(action)
    if action not in OPERATION_TOOLS or tool is None or not isinstance(arguments,dict):
        raise ContractError("operation_action","未知操作或参数对象。")
    errors=tool.argument_errors(arguments)
    if errors:raise ContractError("operation_arguments",errors[0]['message'])
    try:
        args = tool.effective_arguments(arguments)
    except TypeError as exc:raise ContractError("operation_arguments",str(exc)) from exc
    if action in {'start_analysis', 'continue_analysis'}:
        optional = (('obligations',)
                    if action == 'start_analysis' else ('obligations', 'readback'))
        for name in optional:
            if args.get(name) is None:
                args.pop(name, None)
    if not operation_requested(action,args):raise ContractError("operation_arguments","TopN 操作交付须指定 save_as 新对象。")
    if action=="transform_data":
        import json
        from data_agent.tools.data_transform import _transform_parameters
        args={"name":args["name"],"operation":args["operation"],"save_as":args["save_as"],
            "params":json.dumps(_transform_parameters(args),ensure_ascii=False,sort_keys=True,separators=(",",":"))}
    result={"action":action,"arguments":args};encode(result);return result

def operation_sources(action,arguments):
    if action in PROGRAM_OPERATIONS:
        return list(arguments['inputs'])
    if action=='propose_hypotheses':
        return [arguments['data']]
    if action=="synthesize_time_series":
        from data_agent.tools.multifile import _synthesis_parameters
        return _synthesis_parameters(arguments)[0]
    if action=="transform_data":
        from data_agent.tools.data_transform import _transform_sources
        return _transform_sources(arguments)
    return [arguments["name"]] if action in DATASET_OPERATIONS else []

def operation_targets(action,arguments):
    """Dataset names this operation may create or replace in its session."""
    if action in INPUT_OPERATIONS:
        return [arguments['name']]
    if action in DATASET_OPERATIONS and arguments.get('save_as'):
        return [arguments['save_as']]
    return []


from copy import deepcopy

def _input_effect(action, args, before, result, identity_matches):
    extra = {}
    target=args['name'];identity=result.get('data_identity')
    raw_identity=result.get('raw_identity')
    if (result.get('status')!='loaded' or result.get('dataset')!=target or not identity or not raw_identity
            or identity.get('parent_version_ids')!=[raw_identity.get('version_id')]
            or not identity_matches(target,identity)
            or not identity_matches(result.get('raw_dataset',''),raw_identity)):
        raise ContractError('operation_input','实际载入对象/原始父版本与原输入效果不符。')
    if action!='load_sql' and not any(origin.get('file_sha256')==before['input_file']['sha256']
            and origin.get('source_id')==before['input_file']['source_id'] for origin in raw_identity.get('source_origins',[])):
        raise ContractError('operation_input_source','实际原始对象不是执行前绑定文件。')
    if action=='load_sql' and before.get('sql_origin') not in raw_identity.get('source_origins',[]):
        raise ContractError('operation_input_source','SQL原始对象不是执行前的明确只读查询快照。')
    obj={'kind':'dataset','name':target,'identity':deepcopy(identity)}
    if 'source_writes' in result:
        writes=result['source_writes'];raw_name=result['raw_dataset'];archived=result.get('archived_dataset','')
        expected={target:identity,raw_name:raw_identity}
        old=before.get('target_before')
        if old:
            if not archived or archived in expected:
                raise ContractError('operation_input_archive','原活动对象没有独立归档身份。')
            expected[archived]=old
        elif archived:
            raise ContractError('operation_input_archive','新载入对象不应归档其他来源。')
        if (len({target,raw_name})!=2 or writes!=expected
                or any(not identity_matches(name,proof) for name,proof in expected.items())):
            raise ContractError('operation_input_writes','载入原件、分析副本或归档效果与实际来源不一致。')
        extra['source_writes']=deepcopy(expected)
    return obj, extra

def source_change_effect_matches(owner, change, before, result):
    """Check the immutable business transition before resolving live or archived data."""
    source, data = change['source_message_ref'], change['data']
    return (before.get('permission_scope') == 'current_session_business'
            and before.get('source_message_ref') == source
            and owner['id'] in before.get('business_ids', ())
            and before.get('business_source_identities', {}).get(owner['id'], {}).get(data) == change['old_identity']
            and (data != change['replacement'] or before.get('original_source_identity') == change['new_identity'])
            and result.get('status') == 'source_replaced'
            and result.get('source_message_ref') == source
            and result.get('business_requirement_id') == owner['id']
            and result.get('original_request') == owner['original_text']
            and all(result.get(key) == change[key] for key in ('data', 'replacement')))

def _validate_transform_result(receipt,result,binding):
    from data_agent.tools.data_transform import _transform_parameters,_transform_sources
    args=receipt["arguments"];sources=_transform_sources(args)
    identity=binding["data_identities"].get(result.get("dataset"),{})
    expected=[binding["data_identities"].get(n,{}).get("version_id") for n in sources]
    if (result.get("source_dataset")!=args["name"] or result.get("source_datasets")!=sources
            or result.get("parameters")!=_transform_parameters(args) or result.get("operation")!=args["operation"]
            or not all(expected) or identity.get("parent_version_ids")!=expected):
        raise ContractError("native_transform_scope","变换产物的实际参数、全部来源或父版本与原派发不一致。")

    if result.get("aggregate_measurements"):
        observed=result.get('source_observation')
        parameters=_transform_parameters(args)
        for measurement in result['aggregate_measurements']:
            quantity=measurement['quantity']
            if (not isinstance(observed,dict) or measurement.get('population')!='all_source_rows'
                    or measurement.get('source_rows')!=observed.get('rows')
                    or result.get('rows')!=1 or len(result.get('measurement_records',()))!=1):
                raise ContractError('native_transform_measurement','聚合测量未绑定完整源记录与唯一原聚合行。')
            metric=measurement['metric']
            functions=parameters.get('agg',{}).get(metric) if parameters.get('agg') else None
            key=(str(metric)+'_'+('size' if quantity=='rows' else quantity)
                 if isinstance(functions,list) else metric if parameters.get('agg')
                 else 'count' if quantity in {'rows','count'} else metric)
            measured=(observed['rows'] if quantity=='rows' else result['measurement_records'][0].get(key))
            if (quantity not in {'rows','count','sum'} or measurement['value']!=measured
                    or quantity=='rows' and measurement['value']!=observed['rows']):
                raise ContractError('native_transform_measurement','聚合测量与原参数绑定的实际聚合值不一致。')


def _effect_record(session_id, receipt_id, spec, obj, before, binding, extra):
    return {"id":"eff_"+digest(encode([session_id,receipt_id,spec,obj]))[7:31],"session_id":session_id,
        **spec,"object":obj,"before":deepcopy(before),"permission_scope":before["permission_scope"],
        "receipt_id":receipt_id,"result_sha256":binding["result_sha256"],"data_identities":deepcopy(binding["data_identities"]),**extra}
