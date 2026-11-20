"""Actual operation contracts and receipted effects; no publication composition."""
from copy import deepcopy
from data_agent.agent.publication.facts import load_receipt_result, resolve_artifact
from data_agent.agent.publication.contracts import ContractError, encode, digest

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

RECORD_OPERATIONS={'record_data_requirement':('data_requirement','requirement_id'),
    'record_analysis_spec':('analysis_spec','analysis_spec_id'),
    'record_evidence_record':('evidence_record','evidence_id')}

OPERATION_TOOLS=CONVERSATION_OPERATIONS | MCP_CONFIG_OPERATIONS | DATASET_OPERATIONS | FILE_OPERATIONS | SKILL_OPERATIONS | RULE_OPERATIONS | KNOWLEDGE_OPERATIONS | MEMORY_OPERATIONS | INPUT_OPERATIONS | BUSINESS_OPERATIONS | PROGRAM_OPERATIONS | RECORD_OPERATIONS.keys()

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

def operation_deliveries(context, arguments, action):
    """Declare the actual output before dispatch, without adding user obligations."""
    operation=operation_spec(action,arguments)
    sources=operation_sources(action,operation['arguments'])
    return [{'kind':'operation','scope':{**({'datasets':sources} if sources else {}),'operation':operation}}]

def _file_state(path):
    import hashlib
    if path.exists() and not path.is_file():raise ContractError("operation_file","操作对象不是文件。")
    return {"exists":path.is_file(),"sha256":"sha256:"+hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None}

def _operation_path(action,args):
    from data_agent.tools.file_ops import _safe_path,_get_session_output_dir
    from data_agent.tools._utils import sanitize_filename
    if action=="write_file":
        directory=_get_session_output_dir()
        if directory is None:raise ContractError("operation_session","文件交付需要当前会话。")
        path=args["path"].replace("\\","/")
        resolved=_safe_path(path) if path.startswith(("output/","sessions/")) else directory/sanitize_filename(path)
        if not resolved.resolve().is_relative_to(directory.resolve()):raise ContractError("operation_permission","写入越过当前会话输出范围。")
        return resolved
    return _safe_path(args["path"])

def _global_rule_target():
    from data_agent.config import get_config
    from data_agent.tools import knowledge_tools
    knowledge_tools._ensure_instances()
    rules=knowledge_tools._project_rules
    path=rules.path.resolve()
    if path!=(get_config().knowledge_dir/"project_rules.md").resolve():
        raise ContractError("operation_permission","全局规则对象不是配置的规则文件。")
    return rules,path

def _global_knowledge_target():
    from data_agent.config import get_config
    from data_agent.tools import knowledge_tools
    library=knowledge_tools._library();root=get_config().knowledge_dir.resolve()
    if (library.root.resolve()!=root or library.db.path.resolve()!=root/"knowledge.sqlite3"
            or library.library_dir.resolve()!=root/"library"):
        raise ContractError("operation_permission","知识库对象不是配置的全局知识目录及数据库。")
    return library,root

def _knowledge_record(item):
    from dataclasses import asdict
    record=asdict(item);record["status"]=item.status.value;record["source"]=item.source.value
    return record

def _global_memory_target():
    from data_agent.config import get_config
    from data_agent.tools import knowledge_tools
    store=knowledge_tools._memory();root=get_config().knowledge_dir.resolve()
    if store.root.resolve()!=root or store.db.path.resolve()!=root/"knowledge.sqlite3":
        raise ContractError("operation_permission","记忆对象不是配置的全局记忆目录及数据库。")
    return store,root

def _memory_record(item):
    from dataclasses import asdict
    record=asdict(item);record["type"]=item.type.value;record["status"]=item.status.value
    return record

def _resolve_memory_effect(session_id,action,args,before,result):
    store,root=_global_memory_target();old=before.get("object_before",{})
    def reject():raise ContractError("operation_memory","实际记忆条目、状态或完整元数据与执行前对象、参数或原回执不一致。")
    if (before.get("permission_scope")!="configured_global_memory" or old.get("root")!=str(root)
            or old.get("database_path")!=str(store.db.path.resolve()) or not isinstance(result.get("id"),str)):
        reject()
    item=store.get(result["id"])
    if item is None:reject()
    record=_memory_record(item)
    public_keys={"id","type","text","summary","status","confidence","domain","tags","source_session_id","project_id",
                 "updated_at","reason","source_evidence_ids","needs_review","review_note","dedup_key"}
    if (set(result)!=public_keys|{"state","before"} or result["state"]!=record
            or any(result[k]!=record[k] for k in public_keys)):
        reject()
    if action=="create_memory_candidate":
        if (not isinstance(old.get("existing_ids"),list) or record["id"] in old["existing_ids"]
                or result["before"] is not None or not record["created_at"]):reject()
        expected={"id":record["id"],"type":args["memory_type"],"text":args["text"],"summary":args["summary"],
                  "status":"candidate","confidence":float(args["confidence"]),"source_session_id":session_id,
                  "source_message_ids":[],"source_tool_call_ids":[],"project_id":"","domain":args["domain"].strip() or "general",
                  "tags":args["tags"] or [],"last_used_at":"","hit_count":0,"created_at":record["created_at"],
                  "updated_at":record["created_at"],"promotion_target":"none","reason":"","source_evidence_ids":[],
                  "needs_review":False,"review_note":"","dedup_key":""}
        previous=None;changed=True
    else:
        previous=old.get("record")
        if (not isinstance(previous,dict) or previous.get("id")!=args["memory_id"] or record["id"]!=args["memory_id"]
                or old.get("sha256")!=digest(encode(previous)) or result["before"]!=previous
                or previous.get("status") not in {"candidate","confirmed"}):reject()
        expected=deepcopy(previous);changed=previous["status"]=="candidate"
        if changed:
            if not record["updated_at"]:reject()
            expected.update(status="confirmed",confidence=min(0.95,previous["confidence"]+0.15),updated_at=record["updated_at"])
    if record!=expected:reject()
    identity={"sha256":digest(encode(record)),"status":record["status"]}
    return ({"kind":"memory","name":item.id,"identity":identity},
            {"details":{"memory":record,"changed":changed,"transition":{"from":previous["status"] if previous else None,"to":record["status"]}}})

def _skill_state(name):
    from data_agent.tools.skill_tools import _loader
    loader=_loader();skill=loader.get(name)
    if skill is None:return {"exists":False,"enabled":False,"loaded":False,"path":None,"sha256":None}
    path=skill.path.resolve()
    if not any(path.is_relative_to(root.resolve()) for root in loader._dirs):raise ContractError("operation_permission","扩展对象不在配置目录内。")
    return {"exists":True,"enabled":skill.enabled,"loaded":name in loader._loaded,"path":str(path),"sha256":_file_state(path)["sha256"]}

def capture_operation_binding(context,action,arguments, *, frame=None):
    if not operation_requested(action,arguments):return None
    spec=operation_spec(action,arguments);args=spec["arguments"]
    before={"session_id":context.session_id,"operation":spec}
    if action in RECORD_OPERATIONS:
        from data_agent.session.history import load_canonical_history
        from data_agent.agent.request_context import current_request_message
        current = current_request_message(context.session_id, load_canonical_history(context.session_id).messages)
        before.update(source_message_ref=current['request_id'],source_request_sha256=digest(current['content']),
            record_kind=RECORD_OPERATIONS[action][0],permission_scope='current_session_analysis_record')
    elif action in PROGRAM_OPERATIONS:
        before.update(code_sha256=digest(args['code']),permission_scope='current_session_python',
            source_data_identities={name:context.workspace._publication_data_identity(name) for name in args['inputs']})
    elif action in BUSINESS_OPERATIONS:
        from data_agent.session.history import load_canonical_history
        from data_agent.agent.request_context import current_request_message
        current = current_request_message(context.session_id, load_canonical_history(context.session_id).messages)
        before.update(source_message_ref=current['request_id'],
            business_ids=[r['id'] for r in context.analysis_state.answer_requirements if r.get('request_root') and r.get('lifecycle_status')=='active'],
            requirement_hashes=[{'id':r['id'],'business':r.get('business_requirement_id'),
                'source':r.get('source_message_ref'),'parent':r.get('parent_request_id'),'sha256':digest(encode(r))}
                for r in context.analysis_state.answer_requirements],
            permission_scope='current_session_business')
        if action=='replace_current_analysis_source':
            before['original_source_identity']=context.workspace._publication_data_identity(args['data'])
            before['business_source_identities']={r['id']:deepcopy(r.get('source_data_identities', {}))
                for r in context.analysis_state.answer_requirements if r.get('request_root') and r.get('lifecycle_status')=='active'}
        if action=='propose_hypotheses':
            before['source_data_identities']={name:context.workspace._publication_data_identity(name)
                for name in operation_sources(action,args)}
    elif action in INPUT_OPERATIONS:
        before.update(target_before=context.workspace._publication_data_identity(args['name']),permission_scope='current_session_data_input')
        if action!='load_sql':
            from data_agent.tools.data_io import _resolve_source
            path=_resolve_source(args['source'])
            before['input_file']={'sha256':_file_state(path)['sha256'],'source_id':digest(str(path.resolve()))}
            from data_agent.session.uploads import guard_upload_object_replacement
            selection=guard_upload_object_replacement(context,tool_name=action,arguments=args,
                input_file=dict(before['input_file'],path=str(path.resolve()),size=path.stat().st_size),frame=frame)
            if selection:before['upload_object_binding']=selection
        else:before['sql_origin']={'kind':'sql_query','source_id':digest(args['connection_string']),
            'query_sha256':digest(args['query']),'read_only_mode':'sqlite_query_only_verified'}
    elif action in DATASET_OPERATIONS:
        names=operation_sources(action,args)
        identities={n:context.workspace._publication_data_identity(n) for n in names}
        if any(not identity for identity in identities.values()):raise ContractError("operation_source","操作来源没有当前身份。")
        before.update(source_data_identities=identities,existing_objects=list(context.workspace._bound_upload_inventory()),permission_scope="current_task_dataset")
    elif action in CONVERSATION_OPERATIONS:
        from data_agent.tools.report import _conversation_source,_conversation_reports_root
        from data_agent.session.history import list_artifacts
        if args.get("reply_target")=="current_answer":
            before.update(source_reply=None,reports_root=str(_conversation_reports_root(context.session_id)),
                existing_artifact_paths=[r["path"] for r in list_artifacts(context.session_id)],permission_scope="current_session_reply_export")
        else:
            _,source=_conversation_source(context.session_id,args["include_charts"])
            before.update(source_snapshot=source,reports_root=str(_conversation_reports_root(context.session_id)),existing_artifact_paths=[r["path"] for r in list_artifacts(context.session_id)],permission_scope="current_session_conversation_export")
    elif action in FILE_OPERATIONS:
        path=_operation_path(action,args)
        before.update(object_before=dict(_file_state(path),path=str(path.resolve())),permission_scope="existing_safe_file_path")
        if action=="edit_file" and path.is_file():
            content=path.read_text(encoding="utf-8")
            before["expected_sha256"]=digest(content.replace(args["old_text"],args["new_text"],1)) if content.count(args["old_text"])==1 else None
        elif action=="write_file":before["expected_sha256"]=digest(args["content"])
    elif action in MEMORY_OPERATIONS:
        store,root=_global_memory_target()
        old={"root":str(root),"database_path":str(store.db.path.resolve())}
        if action=="create_memory_candidate":
            with store.db.connect() as conn:
                old["existing_ids"]=[r["id"] for r in conn.execute("SELECT id FROM memory_items ORDER BY id")]
        else:
            item=store.get(args["memory_id"])
            if item is None or item.status.value not in {"candidate","confirmed"}:
                raise ContractError("operation_memory_state","确认仅支持待审候选或已确认记忆；目标不存在或状态不支持。")
            old.update(record=_memory_record(item));old["sha256"]=digest(encode(old["record"]))
        before.update(object_before=old,permission_scope="configured_global_memory")
    elif action in KNOWLEDGE_OPERATIONS:
        library,root=_global_knowledge_target()
        with library.db.connect() as conn:
            existing_ids=[r["id"] for r in conn.execute("SELECT id FROM knowledge_items ORDER BY id")]
        before.update(object_before={"root":str(root),"database_path":str(library.db.path.resolve()),"existing_ids":existing_ids},
                      expected_sha256=digest(args["content"]),permission_scope="configured_global_knowledge")
    elif action in MCP_CONFIG_OPERATIONS:
        from data_agent.mcp.config import mcp_config_state
        from data_agent.config import get_config
        before.update(object_before=mcp_config_state(get_config().global_mcp_config_path), permission_scope="configured_global_mcp")
    elif action in RULE_OPERATIONS:
        _,path=_global_rule_target()
        before.update(object_before=dict(_file_state(path),path=str(path)),expected_sha256=digest(args["content"]),permission_scope="configured_global_rules")
    else:
        state=_skill_state(args["name"])
        if action=="delete_skill" and state["exists"]:
            from pathlib import Path
            from data_agent.tools.skill_tools import _loader
            loader=_loader();target=(loader._dirs[0]/args["name"]).resolve()
            if not target.is_relative_to(loader._dirs[0].resolve()) or target/"SKILL.md"!=Path(state["path"]):raise ContractError("operation_permission","删除扩展的实际目录与已发现对象不一致。")
        before.update(object_before=state,permission_scope="current_session_skills" if action in {"load_skill","unload_skill"} else "configured_global_skills")
    return before

def _operation_origin(context, receipt, spec):
    session_id = context.session_id
    action=receipt["tool_name"]
    before=receipt.get("operation_binding")
    domain_only=direct_operation(action,receipt['arguments'])
    from data_agent.agent.publication.facts import load_execution_plan
    plan = load_execution_plan(context, receipt)
    declared=[d for step in plan.get('method_plan', []) if step['step_id']==receipt.get('step_id')
        for d in step.get('required_deliveries', [])
        if d['id'] in receipt.get('required_delivery_ids', []) and d['kind']=='operation' and d['scope'].get('operation')==spec]
    if not plan and domain_only:
        from data_agent.agent.analysis_plan_contracts import normalize_delivery
        outputs = receipt.get('execution_deliveries', [])
        if (outputs and [d['id'] for d in outputs] == receipt.get('required_delivery_ids')
                and all(normalize_delivery(d) == d and d['requirement_id'] in receipt.get('requirement_ids', []) for d in outputs)):
            declared = [d for d in outputs if d['kind'] == 'operation' and d['scope'].get('operation') == spec]
    if (not isinstance(before,dict) or before.get("session_id")!=session_id or before.get("operation")!=spec
            or not receipt.get("required_delivery_ids") or (not declared if domain_only else not receipt.get('plan_id'))):
        raise ContractError("operation_predispatch","操作效果缺少执行前的计划、对象、参数和权限绑定。")
    return before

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

def historical_source_operation(context, receipt, raw):
    """Validate original structured result bytes and pre-dispatch identity."""
    import json
    from data_agent.tools.result_reference import structured_result_digest

    result = json.loads(raw)
    if (not isinstance(result, dict) or result.get('error') or result.get('error_type')
            or structured_result_digest(result) != receipt.get('structured_result_sha256')):
        raise ContractError('archive_receipt', '原换版工具结果不可核。')
    spec = operation_spec(receipt['tool_name'], receipt['arguments'])
    return result, _operation_origin(context, receipt, spec), spec

def resolve_operation_effect(*,session_id,receipt_id):
    return _operation_effect(*load_receipt_result(session_id=session_id, receipt_id=receipt_id, operation=True))

def _operation_effect(context, receipt, result, binding):
    session_id, receipt_id = context.session_id, receipt["id"]
    action=receipt["tool_name"]
    if not operation_requested(action,receipt["arguments"]):return None
    spec = operation_spec(action, receipt['arguments'])
    before = _operation_origin(context, receipt, spec)
    if not isinstance(result,dict):raise ContractError("operation_result","操作结果必须结构化。")
    args=spec["arguments"];extra={}
    if action in CONVERSATION_OPERATIONS and args.get("reply_target")=="current_answer" and result.get("status")=="deferred":
        if before.get("permission_scope")!="current_session_reply_export" or before.get("source_reply") is not None:
            raise ContractError("operation_reply","Deferred current report has an invalid original binding.")
        return None
    if action in RECORD_OPERATIONS:
        import json
        from pathlib import Path
        from data_agent.config import get_config
        from data_agent.session.history import list_artifacts,load_canonical_history
        from data_agent.agent.request_context import _source
        kind,id_key=RECORD_OPERATIONS[action]
        prefix='sessions/'+session_id+'/'
        saved=result.get('saved','')
        if (before.get('permission_scope')!='current_session_analysis_record' or before.get('record_kind')!=kind
                or result.get('type')!=kind or not isinstance(saved,str) or not saved.startswith(prefix+'analysis_flow/')):
            raise ContractError('operation_record','保存结果没有同会话、同类型的实际记录原件。')
        origin=_source(load_canonical_history(session_id),before['source_message_ref'])
        if digest(origin)!=before.get('source_request_sha256') or not any(
                r['id'] in receipt.get('requirement_ids',[]) and r.get('source_message_ref')==before['source_message_ref']
                for r in context.analysis_state.answer_requirements):
            raise ContractError('operation_record_origin','记录保存不属于原规范请求。')
        relative=saved[len(prefix):]
        own=(get_config().sessions_resolved/session_id).resolve();path=(own/relative).resolve()
        if not path.is_relative_to(own/'analysis_flow') or path.suffix!='.json' or not path.is_file():
            raise ContractError('operation_record_scope','记录原件不在原会话的分析记录目录。')
        raw=path.read_bytes();payload=json.loads(raw)
        if not isinstance(payload,dict) or payload.get('id')!=result.get(id_key) or not payload.get('id'):
            raise ContractError('operation_record_identity','记录身份和原保存回执不一致。')
        content=json.dumps({k:v for k,v in payload.items() if k!='artifact_path'},ensure_ascii=False,sort_keys=True,indent=2)
        if raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n')!=content:
            raise ContractError('operation_record_content','记录原件与生产者保存格式不一致。')
        expected='af_'+digest(kind+'\0'+content)[7:47]+'.json'
        if path.name!=expected:raise ContractError('operation_record_digest','记录内容寻址身份不一致。')
        sha=digest(raw.decode('utf-8'))
        registered=[r for r in list_artifacts(session_id) if r.get('path')==saved and r.get('type')==kind and r.get('sha256')==sha]
        if len(registered)!=1:raise ContractError('operation_record_registration','保存记录的原登记或摘要不能核定。')
        obj={'kind':'file','name':relative,'identity':{'exists':True,'sha256':sha}}
        extra={'details':{'record_kind':kind,'record_id':payload['id'],
            'boundary':'仅证明原记录保存；记录内的声明、数值与信心不因此成为已核数据事实。'}}
    elif action in PROGRAM_OPERATIONS:
        from data_agent.tools.sandbox import _output_type_matches
        replay=result.get('replay',{});values=result.get('result_data')
        if (before.get('permission_scope')!='current_session_python' or result.get('inputs')!=args['inputs']
                or result.get('business_parameters')!=(args.get('business_parameters') or {})
                or set(result.get('dataset_reads',[]))!=set(args['inputs'])
                or set(binding['data_identities'])!=set(args['inputs'])
                or before.get('source_data_identities')!=binding['data_identities']
                or result.get('dataset_read_identities')!=binding['data_identities']
                or result.get('outputs')!=args['outputs'] or result.get('result_data_status')!='available'
                or not isinstance(values,dict) or replay.get('code')!=args['code']
                or replay.get('code_sha256')!=digest(args['code']).removeprefix('sha256:')
                or before.get('code_sha256')!=digest(args['code']) or replay.get('timeout_seconds')!=args['timeout']
                or any(o['key'] not in values or not _output_type_matches(values[o['key']],o['kind']) for o in args['outputs'])):
            raise ContractError('operation_python','原程序的实际输入、代码或声明结果不能核定。')
        obj={'kind':'program_output','name':'Python程序结果','identity':{'code_sha256':replay['code_sha256'],'result_sha256':binding['result_sha256']}}
        extra={'details':{'outputs':{o['key']:deepcopy(values[o['key']]) for o in args['outputs']},
            'boundary':'仅证明原代码在声明输入上的实际执行与输出；不证明数据统计或任意专业方法。'}}
    elif action in BUSINESS_OPERATIONS:
        state=context.analysis_state;owner_id=result.get('business_requirement_id')
        owner=next((r for r in state.answer_requirements if r['id']==owner_id),None)
        source=result.get('source_message_ref')
        if (before.get('permission_scope')!='current_session_business' or source!=before.get('source_message_ref')
                or owner is None or owner_id not in before.get('business_ids',[])):
            raise ContractError('operation_business_owner','业务效果没有本轮原请求及执行前所有者。')
        current_ids={r['id'] for r in state.answer_requirements if r.get('request_root') and r.get('source_message_ref')==source}
        by_id={r['id']:r for r in state.answer_requirements}
        for old in before.get('requirement_hashes',[]):
            if old['business']!=owner_id and old['id'] not in current_ids and old['parent'] not in current_ids:
                if old['id'] not in by_id or digest(encode(by_id[old['id']]))!=old['sha256']:
                    raise ContractError('operation_business_scope','业务变更影响了其他原分析。')
        if action=='start_analysis':
            proof=owner.get('business_request')
            valid=(result.get('status')=='started' and owner.get('source_message_ref')==source
                and proof == {'action':action,'arguments':args,'owner_id':owner_id,'source_message_ref':source}
                and owner.get('business_requirement_id')==owner_id
                and set(owner.get('source_data_identities',{}))==set(args['datasets'])
                and all(context.workspace._receipt_identity_matches(n,i) for n,i in owner['source_data_identities'].items()))
        elif action=='continue_analysis':
            proof=next((r for r in owner.get('continuation_refs',[]) if r['source_message_ref']==source),None)
            valid=result.get('status')=='continued' and owner.get('lifecycle_status')=='active' and proof is not None
        elif action in {'withdraw_current_analysis','replace_current_analysis_source'}:
            operation='withdraw' if action=='withdraw_current_analysis' else 'replace_source'
            proof=next((c for c in owner.get('business_changes',[]) if c['source_message_ref']==source and c['operation']==operation
                and (c.get('scope')==args.get('scope') if operation=='withdraw' else
                     c['data']==args['data'] and c['replacement']==args['replacement'])),None)
            valid=proof is not None and result.get('status')==('withdrawn' if operation=='withdraw' else 'source_replaced')
            if valid and operation=='withdraw':
                expected=before.get('withdrawal')
                valid=bool(expected and proof==dict(expected,source_message_ref=source,operation='withdraw'))
                valid=valid and all(rid in by_id and by_id[rid].get('lifecycle_status')=='withdrawn'
                    and by_id[rid].get('retired_by',{}).get('source_message_ref')==source for rid in proof['requirement_ids'])
                valid=valid and all(rid in by_id and not ({d['id'] for d in removed}&{d['id'] for d in by_id[rid].get('necessary_deliveries',[])})
                    for rid,removed in proof.get('withdrawn_deliveries',{}).items() if by_id.get(rid,{}).get('lifecycle_status')=='active')
            if valid and operation=='replace_source':
                valid=(context.workspace._receipt_identity_matches(proof['replacement'],proof['new_identity'])
                    and context.workspace._publication_data_identity(args['data'])==before.get('original_source_identity')
                    and proof['old_identity']==before.get('business_source_identities',{}).get(owner_id,{}).get(args['data'],proof['old_identity']))
                if valid and args['data'] == args['replacement']:
                    load_id=proof.get('reload_receipt_id','')
                    loads=[r for r in state.tool_receipts if r['id']==load_id and r['tool_name'] in INPUT_OPERATIONS
                           and current_ids.intersection(r.get('requirement_ids', []))]
                    loaded=resolve_operation_effect(session_id=session_id,receipt_id=load_id) if len(loads)==1 else None
                    valid=bool(loaded and proof['old_identity']==before.get('business_source_identities',{}).get(owner_id,{}).get(args['data'])
                        and loaded['action'] in INPUT_OPERATIONS
                        and loaded['object']['name']==args['replacement'] and loaded['object']['identity']==proof['new_identity']
                        and proof['new_identity']!=proof['old_identity'])
        else:
            reference=result.get('reference',{})
            proof=next((r for r in state.hypothesis_sets if all(r.get(k)==v for k,v in reference.items())),None)
            valid=result.get('status')=='registered' and proof is not None and reference.get('business_requirement_id')==owner_id
            if valid:
                from pathlib import Path
                from data_agent.config import get_config
                own=(get_config().sessions_resolved/session_id).resolve();path=Path(proof['artifact_path']).resolve()
                if not path.is_relative_to(own):raise ContractError('operation_hypothesis','候选原件越出原会话。')
                resolve_artifact(session_id=session_id,artifact_id=proof['id'],path=path.relative_to(own).as_posix(),
                    kind='hypothesis_set',description='实际登记候选',expected_sha256=proof['sha256'])
                import json
                valid=encode(json.loads(path.read_text('utf-8')))==encode(result.get('hypothesis_set'))
                identities=before.get('source_data_identities',{})
                valid=valid and set(identities)==set(operation_sources(action,args)) and all(
                    identity and context.workspace._receipt_identity_matches(name,identity)
                    and result['hypothesis_set']['source_data_identity']==identity for name,identity in identities.items())
        if not valid:raise ContractError('operation_business_state','实际业务变更与原记录不符。')
        obj={'kind':'business_task','name':owner['original_text'],'identity':{'business_requirement_id':owner_id,'change_sha256':digest(encode(proof))}}
        extra={'details':{'status':result['status'],'source_message_ref':source,'boundary':'仅证明此项原业务状态变更；不提供数据统计或专业验证。'}}
        if action=='propose_hypotheses':
            extra['details']['candidates']=[{'statement':h['claim'],'status':h['status']} for h in result['hypothesis_set']['hypotheses']]
    elif action in INPUT_OPERATIONS:
        obj,extra=_input_effect(action,args,before,result,context.workspace._receipt_identity_matches)
    elif action in DATASET_OPERATIONS:
        target=result.get("dataset");identity=binding["data_identities"].get(target)
        sources=before.get("source_data_identities",{});names=operation_sources(action,args)
        if action=="transform_data":_validate_transform_result(receipt,result,binding)
        if action in {"top_n", "synthesize_time_series"}:
            _validate_workspace_result(context, receipt, result)
        source_matches=(result.get("source_datasets")==names if action=="synthesize_time_series" else result.get("source_dataset")==args["name"])
        if not identity or target in before.get("existing_objects",[]) or not source_matches or not sources or set(sources)!=set(names) or identity.get("parent_version_ids")!=[sources.get(n,{}).get("version_id") for n in names] or any(binding["data_identities"].get(n)!=i for n,i in sources.items()):
            raise ContractError("operation_parent","实际新对象与执行前来源/父版本不一致。")
        if args.get("save_as") and args["save_as"]!=target:raise ContractError("operation_target","新对象不是指定目标。")
        obj={"kind":"dataset","name":target,"identity":deepcopy(identity)}
        if action=="synthesize_time_series":
            extra={"details":{"observation":deepcopy(result["observation"]),"missing_aligned_dates":deepcopy(result["missing_aligned_dates"])}}
            if result["completion_gaps"]:extra["completion_gap"]={"status":"evidence_insufficient","reason":"新对齐表已创建；"+" ".join(result["completion_gaps"])}
        elif action=="clean_data":extra=_cleaning_effect_details(context,args,result,target)
        elif action=="apply_type_conversion":extra=_conversion_effect_details(context,args,result,target)
        elif action=="transform_data" and args["operation"]=="resample":extra=_resample_effect_details(context,args,result)
    elif action in CONVERSATION_OPERATIONS:
        obj,extra=_resolve_conversation_effect(session_id,args,before,result)
    elif action in FILE_OPERATIONS:
        path=_operation_path(action,args);current=_file_state(path)
        if str(path.resolve())!=before["object_before"]["path"] or current["sha256"]!=before.get("expected_sha256") or not current["exists"] or result.get("sha256")!=current["sha256"]:
            raise ContractError("operation_file","实际文件字节与执行前参数或原回执不一致。")
        from data_agent.tools.file_ops import _safe_path
        if _safe_path(result["path"]).resolve()!=path.resolve():raise ContractError("operation_target","文件结果引用与实际对象不同。")
        obj={"kind":"file","name":result["path"],"identity":current}
    elif action in MEMORY_OPERATIONS:
        obj,extra=_resolve_memory_effect(session_id,action,args,before,result)
    elif action in KNOWLEDGE_OPERATIONS:
        from data_agent.knowledge.library import _safe_domain
        library,root=_global_knowledge_target();old=before.get("object_before",{})
        def reject_knowledge():raise ContractError("operation_knowledge","实际新知识条目、正文、数据库元数据与执行前对象、参数或原回执不一致。")
        if (before.get("permission_scope")!="configured_global_knowledge" or old.get("root")!=str(root)
                or old.get("database_path")!=str(library.db.path.resolve())
                or before.get("expected_sha256")!=digest(args["content"])
                or not isinstance(old.get("existing_ids"),list) or not isinstance(result.get("id"),str)
                or result["id"] in old["existing_ids"]):reject_knowledge()
        item=library.get(result["id"])
        if item is None:reject_knowledge()
        record=_knowledge_record(item)
        expected={"title":args["title"],"domain":_safe_domain(args["domain"]) if args["domain"].strip() else "general",
                  "content":args["content"],"summary":args["summary"],"tags":args["tags"] or [],
                  "version":1,"status":"active","source":"user","deprecated_at":"","supersedes":"","superseded_by":""}
        path=library._resolve_library_path(item.path);current=_file_state(path)
        if (record!=result or any(record[k]!=v for k,v in expected.items()) or not record["created_at"]
                or record["created_at"]!=record["updated_at"] or not current["exists"]
                or current["sha256"]!=before["expected_sha256"]):reject_knowledge()
        metadata={k:v for k,v in record.items() if k!="content"}
        obj={"kind":"file","name":item.path.replace("\\","/"),"identity":dict(current,path=str(path),database_path=str(library.db.path.resolve()),knowledge=metadata)}
        extra={"details":{"knowledge":metadata}}
    elif action in MCP_CONFIG_OPERATIONS:
        from data_agent.mcp.config import MCPConfig, mcp_config_state
        from data_agent.tools.mcp_tools import _next_mcp_config
        from data_agent.config import get_config
        current=mcp_config_state(get_config().global_mcp_config_path);old=before.get("object_before",{})
        try:
            expected=_next_mcp_config(MCPConfig(**old["configuration"]),action,args)
        except (KeyError,TypeError,ValueError) as exc:
            raise ContractError("operation_mcp","执行前MCP配置无效。") from exc
        if (before.get("permission_scope")!="configured_global_mcp" or old.get("path")!=current["path"]
                or set(result)!={"path","before","state"} or result.get("path")!=current["path"]
                or result.get("before")!=old or result.get("state")!=current or not current["exists"]
                or expected is None or current["configuration"]!=expected.model_dump(exclude_none=True)
                or binding["data_identities"]):
            raise ContractError("operation_mcp","实际MCP配置、文件摘要与执行前对象、完整参数或原回执不一致。")
        obj={"kind":"file","name":"global/mcp_servers.yaml","identity":deepcopy(current)}
        extra={"details":{"server":args["name"],"changed":old["configuration"]!=current["configuration"],
            "boundary":"仅核验全局配置保存；未核验连接、断连或远端执行状态。"}}
    elif action in RULE_OPERATIONS:
        rules,path=_global_rule_target();current=_file_state(path);old=before.get("object_before",{})
        expected=digest(args["content"])
        if (old.get("path")!=str(path) or before.get("permission_scope")!="configured_global_rules"
                or before.get("expected_sha256")!=expected or not current["exists"] or current["sha256"]!=expected
                or result.get("path")!=str(path) or result.get("state")!=current
                or result.get("before")!={k:old.get(k) for k in ("exists","sha256")}
                or rules.content!=args["content"]):
            raise ContractError("operation_rules","实际全局规则文件、提示内容与执行前对象、参数或原回执不一致。")
        obj={"kind":"file","name":"global/project_rules.md","identity":dict(current,path=str(path))}
    else:
        current=_skill_state(args["name"]);old=before["object_before"]
        expected={"load_skill":("loaded",True),"unload_skill":("loaded",False),"enable_skill":("enabled",True),"disable_skill":("enabled",False),"delete_skill":("exists",False)}[action]
        if not old["exists"] or current[expected[0]]!=expected[1] or result.get("state")!=current:
            raise ContractError("operation_skill","扩展效果未满足请求状态或原对象不存在。")
        if action=="delete_skill":
            from pathlib import Path
            if Path(old["path"]).exists():raise ContractError("operation_skill","原扩展文件仍存在。")
        elif old["path"]!=current["path"]:raise ContractError("operation_skill","扩展对象身份变化。")
        obj={"kind":"skill","name":args["name"],"identity":current}
    return {"id":"eff_"+digest(encode([session_id,receipt_id,spec,obj]))[7:31],"session_id":session_id,
        **spec,"object":obj,"before":deepcopy(before),"permission_scope":before["permission_scope"],
        "receipt_id":receipt_id,"result_sha256":binding["result_sha256"],"data_identities":deepcopy(binding["data_identities"]),**extra}

def _resolve_conversation_effect(session_id,args,before,result):
    from data_agent.tools.report import _conversation_source,_conversation_reports_root,_conversation_outputs
    def reject():raise ContractError("operation_conversation","导出文件、参数或原会话/答案/图表来源与执行前绑定不一致。")
    if args.get("reply_target")=="current_answer":
        from data_agent.agent.publication.accepted_answers import read_answer
        from data_agent.session.history import load_canonical_history
        source=before.get("source_reply")
        if (before.get("permission_scope")!="current_session_reply_export" or not isinstance(source,dict)
                or before.get("reports_root")!=str(_conversation_reports_root(session_id))
                or result.get("parameters")!=args or result.get("source_reply")!=source):raise ContractError("operation_reply_binding","Current reply original parameters/permission/source mismatch")
        owners=[m for m in load_canonical_history(session_id).messages if m.get("reply_id")==source.get("reply_id") and m.get("answer_ref")==source.get("answer_ref")]
        if len(owners)!=1 or owners[0].get("answer_ref")!=source.get("answer_ref"):raise ContractError("operation_reply_owner","Current reply has no exact canonical owner")
        accepted=read_answer(session_id,source["answer_ref"])
        if owners[0].get("content")!=accepted["body"]:raise ContractError("operation_reply_body","Original reply body differs from AcceptedAnswer")
        outputs=_conversation_outputs(session_id,result)
        if (outputs!=result.get("outputs") or result.get("status")!="exported" or len(outputs)!=1
                or outputs[0]["format"]!=args["format"] or any(o["path"] in before.get("existing_artifact_paths",[]) for o in outputs)):raise ContractError("operation_reply_output","Current reply export bytes/status/format/fresh artifact mismatch")
        main=outputs[0]
        return {"kind":"file","name":main["path"],"identity":{"exists":True,"sha256":main["sha256"],"format":main["format"]}}, {"details":{"format":main["format"],"outputs":outputs,"source_reply":source,"boundary":"只导出这份已保存原AcceptedAnswer；原正文和保存时的交付状态不回写。"}}
    source=before.get("source_snapshot")
    if (before.get("permission_scope")!="current_session_conversation_export" or not isinstance(source,dict)
            or before.get("reports_root")!=str(_conversation_reports_root(session_id))
            or result.get("parameters")!=args or result.get("source_binding")!=source):reject()
    _,current=_conversation_source(session_id,args["include_charts"],source)
    outputs=_conversation_outputs(session_id,result)
    if current!=source or outputs!=result.get("outputs") or any(o["path"] in before.get("existing_artifact_paths",[]) for o in outputs):reject()
    status=result.get("status");partial=status=="degraded"
    if (result.get("type")!="conversation" or result.get("format")!=args["format"]
            or status not in {"exported","degraded"} or partial and args["format"]!="pdf"):reject()
    expected=[args["format"]]+(["html"] if args["format"]=="pdf" else []) if not partial else ["html"]
    if [o["format"] for o in outputs]!=expected:reject()
    main=outputs[0];extra={"details":{"format":main["format"],"requested_format":args["format"],"outputs":outputs,
                                    "source_message_count":source["message_count"],"boundary":"仅证明已绑定公开会话快照的导出，不验证正文中的数据结论。"}}
    if partial:
        if not isinstance(result.get("reason"),str) or not result["reason"]:reject()
        extra["completion_gap"]={"status":"evidence_insufficient","reason":"PDF未生成；已保存HTML备用件。"+result["reason"]}
    return {"kind":"file","name":main["path"],"identity":{"exists":True,"sha256":main["sha256"],"format":main["format"]}},extra

def _validate_transform_result(receipt,result,binding):
    from data_agent.tools.data_transform import _transform_parameters,_transform_sources
    args=receipt["arguments"];sources=_transform_sources(args)
    identity=binding["data_identities"].get(result.get("dataset"),{})
    expected=[binding["data_identities"].get(n,{}).get("version_id") for n in sources]
    if (result.get("source_dataset")!=args["name"] or result.get("source_datasets")!=sources
            or result.get("parameters")!=_transform_parameters(args) or result.get("operation")!=args["operation"]
            or not all(expected) or identity.get("parent_version_ids")!=expected):
        raise ContractError("native_transform_scope","变换产物的实际参数、全部来源或父版本与原派发不一致。")

def _resample_effect_details(context,args,result):
    from data_agent.tools.data_transform import _transform_parameters
    actual=context.workspace._publication_resample_audit(args["name"],_transform_parameters(args).get("date_col",""))
    if actual is None or result.get("resample_audit")!=actual or result.get("status")!=("partial" if actual["excluded_rows"] else "complete"):
        raise ContractError("native_resample_scope","重采样有效/排除范围与实际来源或完成状态不一致。")
    extra={"details":{"resample_audit":deepcopy(actual)}}
    if actual["excluded_rows"]:
        extra["completion_gap"]={"status":"evidence_insufficient","reason":f"新表已创建；{actual['effective_rows']} 条有效日期记录已计算，{actual['excluded_rows']} 条日期缺失或无法解析的记录已排除，原请求范围未完整覆盖。"}
    return extra

def _conversion_effect_details(context,args,result,target):
    rows=result.get("conversion_audit")
    def reject():raise ContractError("operation_conversion","类型转换审计与实际新表、参数或完成状态不一致。")
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):reject()
    if len({r.get("column") for r in rows})!=len(rows):reject()
    if not args["auto"] and (len(rows)!=1 or rows[0].get("column")!=args["column"] or rows[0].get("to")!=args["target_type"]):reject()
    applied={r["column"]:r for r in result.get("auto_applied",[])} if args["auto"] else {}
    if args["auto"] and set(applied)!={r.get("column") for r in rows}:reject()
    from data_agent.tools.registry import registry
    allowed=registry.get("apply_type_conversion").parameters["properties"]["target_type"]["enum"]
    requests=[]
    for row in rows:
        if not row.get("to") or row["to"] not in allowed:reject()
        item=applied.get(row.get("column"),{})
        if args["auto"] and "error" not in item and item.get("converted_to")!=row.get("to"):reject()
        requests.append((row.get("column"),row.get("to"),item.get("error","")))
    actual=context.workspace._publication_conversion_audit(args["name"],target,requests)
    if actual is None or actual!=rows:reject()
    partial=any(r["conversion_failures"] or r["reason"] for r in actual)
    if result.get("status")!=("partial" if partial else "complete"):reject()
    extra={"details":{"conversion_audit":deepcopy(actual)}}
    if args["auto"]:extra["details"]["skipped"]=deepcopy(result.get("skipped",[]))
    if partial:
        extra["completion_gap"]={"status":"evidence_insufficient","reason":"新表已创建；部分类型转换未完成："+"；".join(str(r["column"])+"："+str(r["conversion_failures"])+" 条无法转换（"+r["reason"]+"）" for r in actual if r["conversion_failures"] or r["reason"])}
    return extra

def _cleaning_effect_details(context,args,result,target):
    columns=[c.strip() for c in args["columns"].split(",") if c.strip()] if args["columns"] else ()
    source=context.workspace._publication_cleaning_state(args["name"],columns,args["deduplicate"])
    child=context.workspace._publication_cleaning_state(target,columns)
    report=result.get("missing_handling",{});rows=report.get("columns",[])
    def reject():raise ContractError("operation_cleaning","清洗回执计数、范围或完成状态与实际对象不一致。")
    if not source or not child or report.get("strategy")!=args["missing_strategy"] or not isinstance(rows,list):reject()
    if [r.get("column") for r in rows]!=[r["column"] for r in source["columns"]]:reject()
    if result.get("final_rows")!=child["rows"] or result.get("rows_removed")!=result.get("original_rows",-1)-child["rows"]:reject()
    stage_rows=report.get("rows_after_strategy")
    if type(stage_rows) is not int or not child["rows"]<=stage_rows<=source["rows"]:reject()
    for row,before,after in zip(rows,source["columns"],child["columns"]):
        if any(type(row.get(k)) is not int or row[k]<0 for k in ("missing_before","filled","missing_after_strategy","missing_after")):reject()
        if row["missing_before"]!=before["missing"] or row["missing_after"]!=after["missing"] or not isinstance(row.get("reason"),str):reject()
        stage=row["missing_after_strategy"]
        if not row["missing_after"]<=stage<=row["missing_before"]:reject()
        expected=row["missing_before"]-stage if args["missing_strategy"].startswith("fill_") else 0
        if row["filled"]!=expected:reject()
        if args["missing_strategy"]=="drop" and stage:reject()
        if args["missing_strategy"]=="keep" and stage!=row["missing_before"]:reject()
        if args["outlier_strategy"]!="drop" and row["missing_after"]!=stage:reject()
    if report.get("filled")!=sum(r["filled"] for r in rows) or report.get("remaining")!=sum(r["missing_after"] for r in rows):reject()
    partial=args["missing_strategy"]!="keep" and bool(report["remaining"])
    if result.get("status")!=("partial" if partial else "complete"):reject()
    extra={"details":{"missing_handling":deepcopy(report)}}
    if partial:
        unresolved=[str(r["column"])+"："+str(r["missing_after"])+" 条缺失（"+r["reason"]+"）" for r in rows if r["missing_after"]]
        extra["completion_gap"]={"status":"evidence_insufficient","reason":"新表已创建；所选范围仍有未解决缺失："+"；".join(unresolved)}
    return extra

_EXACT_WORKSPACE_RESULTS = {
    "forecast": ("_publication_forecast_result", "预测时间戳、点值、留出误差、残差启发带、真实筛样或参数与原来源不一致。"),
    "analyze_time_series": ("_publication_time_series_result", "时间序列原统计、逐记录趋势、完整窗口、自相关候选或有效范围与实际来源不一致。"),
    "synthesize_time_series": ("_publication_time_synthesis_result", "多来源日聚合原值、有限范围、参数、来源身份或实际派生对象与原回执不一致。"),
    "attribution_analysis": ("_publication_factor_result", "因素系数、HC3/Holm 推断、VIF、真实筛样或单位/时间范围与原来源不一致。"),
    "contribute_decomposition": ("_publication_contribution_result", "贡献分解的原算法、均值/条数、窗口、百分比分母或排除范围与真实来源不一致。"),
    "top_n": ("_publication_top_n_result", "TopN 原值、排序范围、参数或真实派生对象与来源不一致。"),
    "segmentation_analysis": ("_publication_segmentation_result", "分群实际簇数、原特征/算法参数、样本描述或缺失排除范围与真实来源不一致。"),
    "cohort_analysis": ("_publication_cohort_result", "留存月份轴、原参数、去重人数/比例或观测排除范围与真实来源不一致。"),
    "funnel_analysis": ("_publication_funnel_result", "漏斗路径、总体/分组、计数/比例与原派发和实际范围不一致。"),
}

def _validate_workspace_result(context, receipt, result):
    tool = receipt["tool_name"]
    owner, reason = _EXACT_WORKSPACE_RESULTS[tool]
    actual = getattr(context.workspace, owner)(receipt["arguments"])
    if tool == "funnel_analysis":
        result = {key: value for key, value in result.items() if key != "_suggested_next"}
    if actual is None or result != actual or (tool == "cohort_analysis" and "error" in actual):
        raise ContractError("result_contract_mismatch", reason)
