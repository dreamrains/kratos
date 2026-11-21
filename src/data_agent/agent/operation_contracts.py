"""Existing operation shapes and declared input normalization; no effects or grants."""
from data_agent.agent.publication.contracts import ContractError, encode, digest
import json

DATASET_OPERATIONS=frozenset({"derive_features","derive_field","clean_data","apply_type_conversion","transform_data","top_n","synthesize_time_series"})

FILE_OPERATIONS=frozenset({"write_file","edit_file"})

SKILL_OPERATIONS=frozenset({"load_skill","unload_skill","enable_skill","disable_skill","delete_skill"})

RULE_OPERATIONS=frozenset({"update_project_rules"})

KNOWLEDGE_OPERATIONS=frozenset({"create_knowledge_item"})

MEMORY_OPERATIONS=frozenset({"create_memory_candidate","confirm_memory"})

MCP_CONFIG_OPERATIONS=frozenset({"add_mcp_server","enable_mcp_server","disable_mcp_server","delete_mcp_server"})

CONVERSATION_OPERATIONS=frozenset({"export_conversation"})

INPUT_OPERATIONS=frozenset({'load_data','reload_data','load_sql'})

BUSINESS_OPERATIONS=frozenset({'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source','propose_hypotheses'})

PROGRAM_OPERATIONS=frozenset({'run_python'})
TASK_OPERATIONS=frozenset({'task_create','task_get','task_update'})

RECORD_OPERATIONS={'record_data_requirement':('data_requirement','requirement_id'),
    'record_analysis_spec':('analysis_spec','analysis_spec_id'),
    'record_evidence_record':('evidence_record','evidence_id')}

OPERATION_TOOLS=CONVERSATION_OPERATIONS | MCP_CONFIG_OPERATIONS | DATASET_OPERATIONS | FILE_OPERATIONS | SKILL_OPERATIONS | RULE_OPERATIONS | KNOWLEDGE_OPERATIONS | MEMORY_OPERATIONS | INPUT_OPERATIONS | BUSINESS_OPERATIONS | PROGRAM_OPERATIONS | TASK_OPERATIONS | RECORD_OPERATIONS.keys()

def operation_requested(action,arguments):
    return action in OPERATION_TOOLS and (action not in {"top_n","synthesize_time_series"} or bool(arguments.get("save_as")))

def direct_operation(action,arguments):
    """Non-dataset operations retain their own permission and effect authority."""
    return (action not in DATASET_OPERATIONS and not (action in PROGRAM_OPERATIONS and arguments.get('inputs'))
            and operation_requested(action,arguments))

def operation_spec(action,arguments):
    from jsonschema import Draft7Validator
    from data_agent.tools.registry import registry
    tool=registry.get(action)
    if action not in OPERATION_TOOLS or tool is None or not isinstance(arguments,dict):
        raise ContractError("operation_action","未知操作或参数对象。")
    errors=list(Draft7Validator(tool.parameters).iter_errors(arguments))
    if errors:raise ContractError("operation_arguments",errors[0].message)
    try:
        args = tool.effective_arguments(arguments)
    except TypeError as exc:raise ContractError("operation_arguments",str(exc)) from exc
    if action in {'start_analysis', 'continue_analysis'}:
        optional = (('obligations', 'comparison_charts', 'missing_source', 'report_export_text')
                    if action == 'start_analysis' else ('obligations', 'readback'))
        for name in optional:
            if args.get(name) is None:
                args.pop(name, None)
    if action in CONVERSATION_OPERATIONS and args.get("reply_target")=="conversation":
        args.pop("reply_target")  # Preserve historical normalized operation identities.
    if not operation_requested(action,args):raise ContractError("operation_arguments","TopN 操作交付须指定 save_as 新对象。")
    if action=="transform_data":
        import json
        from data_agent.tools.data_transform import _transform_parameters
        args={"name":args["name"],"operation":args["operation"],"save_as":args["save_as"],
            "params":json.dumps(_transform_parameters(args),ensure_ascii=False,sort_keys=True,separators=(",",":"))}
    if action in CONVERSATION_OPERATIONS:
        from data_agent.tools.report import _conversation_format
        args["format"]=_conversation_format(args["format"])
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


def _effect_record(session_id, receipt_id, spec, obj, before, binding, extra):
    return {"id":"eff_"+digest(encode([session_id,receipt_id,spec,obj]))[7:31],"session_id":session_id,
        **spec,"object":obj,"before":deepcopy(before),"permission_scope":before["permission_scope"],
        "receipt_id":receipt_id,"result_sha256":binding["result_sha256"],"data_identities":deepcopy(binding["data_identities"]),**extra}


def task_json_value(value, default=None):
    if value in (None, ""):
        return default
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def task_workflow_fields(data: dict) -> dict:
    fields = {}
    for key in (
        "workflow_id",
        "project_name",
        "stage",
        "node_type",
        "analysis_spec_id",
        "analysis_plan_id",
        "step_id",
        "dataset_inputs",
        "dataset_contract_ids",
        "combination_mode",
        "required_evidence_step_ids",
        "required_data",
        "expected_output",
        "evidence_ids",
        "confirmation_ids",
        "result_summary",
        "limitations",
        "confidence",
        "required_capability",
        "evidence_requirements",
        "satisfied_evidence_requirements",
        "confirmation_policy",
        "plan_id",
        "plan_version",
        "plan_status",
        "task_kind",
        "source",
        "superseded_by",
        "archived_at",
        "completed_by",
        "completed_at",
    ):
        if key in data:
            fields[key] = data[key]
    return fields


def single_task_update_fields(data):
    """Preserve single-update optional defaults; batch keeps explicit empty/zero."""
    structured = {'evidence_ids', 'confirmation_ids', 'evidence_requirements', 'confirmation_policy'}
    return {key: (task_json_value(data[key]) if key in structured else data[key])
            for key in ('result_summary', 'evidence_ids', 'confirmation_ids', 'limitations',
                        'confidence', 'stage', 'node_type', 'expected_output',
                        'required_capability', 'evidence_requirements', 'confirmation_policy')
            if data.get(key)}


def task_update_fields(data, *, batch=False):
    """The existing single defaults and batch explicit null/empty distinction."""
    changes=task_workflow_fields(data) if batch else single_task_update_fields(data)
    changes={key:value for key,value in changes.items() if value is not None}
    for key in ('status','owner'):
        if key in data and (data[key] is not None if batch else bool(data[key])):
            changes[key]=data[key]
    return changes


def ordinary_task_creation_fields(data, project_name, item=None):
    """One interpretation of the existing ordinary metadata defaults and batch overrides."""
    fields = {key: data.get(key, '') for key in
              ('workflow_id', 'stage', 'node_type', 'analysis_spec_id',
               'expected_output', 'required_capability')}
    fields['project_name'] = data.get('project_name') or project_name
    for key in ('required_data', 'evidence_ids', 'confirmation_ids', 'evidence_requirements'):
        fields[key] = task_json_value(data.get(key, ''), [])
    fields['confirmation_policy'] = task_json_value(data.get('confirmation_policy', ''), {})
    if item is not None:
        fields.update(task_workflow_fields(item))
    return fields


TASK_HOST_FIELDS = frozenset({'id', 'instance_id', 'plan_id', 'plan_version', 'plan_status', 'analysis_plan_id',
    'step_id', 'plan_sha256', 'requirement_ids', 'required_delivery_ids', 'dataset_inputs',
    'dataset_contract_ids', 'combination_mode', 'required_evidence_step_ids'})


def task_result_identity(result):
    """Read the one actual creation result; multiple rows never imply a first handle."""
    if not isinstance(result, dict):
        raise ContractError('task_result_dependency', '任务前序没有结构化原结果。')
    handle = result.get('task')
    rows = result.get('tasks', [result])
    if (not isinstance(handle, dict) or set(handle) != {'id'}
            or type(handle['id']) is not int or handle['id'] <= 0
            or not isinstance(rows, list) or len(rows) != 1
            or not isinstance(rows[0], dict) or rows[0].get('id') != handle['id']
            or type(rows[0].get('id')) is not int):
        raise ContractError('task_result_dependency', '前序须有唯一真实整数任务结果。')
    instance = rows[0].get('instance_id')
    if (not isinstance(instance, str) or len(instance) != 32
            or any(c not in '0123456789abcdef' for c in instance)):
        raise ContractError('task_result_dependency', '前序任务没有稳定实例身份。')
    return handle['id'], instance


def resolve_task_result_bindings(record, frozen, originals):
    """Pure restoration shared by live dispatch and historical effect verification.

    Callers supply originals already verified by facts. This function neither
    reads current task state nor grants permission or loads an original.
    """
    from data_agent.agent.authorization_contracts import task_result_references
    actions = record['request_original']['input']['proposed_actions']
    args = deepcopy(frozen['action']['arguments'])
    bindings = frozen.get('task_result_bindings', [])
    refs = task_result_references(frozen['name'], args)
    if ([(path, ref['producer_index']) for path, ref in refs]
            != [(b['argument_path'], b['producer_index']) for b in bindings]):
        raise ContractError('task_result_reference', '冻结参数和任务依赖不一致。')
    updates = json.loads(args['updates']) if args.get('updates') else None
    proofs = []
    for binding in bindings:
        matches = [(slot, row) for slot, row in actions.items()
                   if row.get('call_id') == binding['producer_call_id']
                   and row.get('response_index') == binding['producer_index']
                   and row.get('response_actions_sha256') == frozen.get('response_actions_sha256')]
        if (len(matches) != 1 or matches[0][0] not in record['allowed_contracts']
                or matches[0][1]['name'] != 'task_create'
                or binding['producer_index'] >= frozen['response_index']
                or binding['result_path'] != ['task', 'id']):
            raise ContractError('task_result_reference', '准确前序和后继须由同一次 C14 批准。')
        slot, producer = matches[0]
        values = originals.get(producer['call_id'], [])
        if len(values) != 1:
            raise ContractError('task_result_dependency', '准确前序尚无唯一成功原回执。')
        receipt, result = values[0]
        expected = {'request_id': record['binding']['request_id'],
                    'authorization_digest': record['input_digest'], 'slot': slot,
                    'approved_call_id': producer['call_id'], 'actual_call_id': receipt.get('tool_call_id')}
        if (receipt.get('task_action_binding') != expected or receipt['tool_name'] != 'task_create'
                or operation_spec(receipt['tool_name'],receipt['arguments']) != producer['action']):
            raise ContractError('task_result_reference', '前序原件不属于准确已批创建动作。')
        task_id, instance = task_result_identity(result)
        path = binding['argument_path']
        if path == ['task_id']:
            args['task_id'] = task_id
        elif (len(path) == 3 and path[0] == 'updates' and type(path[1]) is int
              and path[2] == 'task_id' and updates is not None):
            updates[path[1]]['task_id'] = task_id
        else:
            raise ContractError('task_result_reference', '任务引用参数位置无效。')
        proofs.append({**deepcopy(binding), 'producer_receipt_id': receipt['id'],
                       'producer_detail_ref': deepcopy(receipt['detail_ref']),
                       'task_id': task_id, 'task_instance_id': instance})
    if updates is not None and bindings:
        args['updates'] = encode(updates)
    return args, proofs
