"""Actual operation contracts and receipted effects; no publication composition."""
import data_agent.agent.operation_contracts as _owner_data_agent_agent_operation_contracts
import data_agent.agent.publication.facts as _owned_facts
from copy import deepcopy
from data_agent.agent.publication.facts import load_receipt_result, resolve_artifact
from data_agent.agent.publication.contracts import ContractError, encode, digest


def operation_deliveries(context, arguments, action):
    """Declare the actual output before dispatch, without adding user obligations."""
    operation=_owner_data_agent_agent_operation_contracts.operation_spec(action,arguments)
    sources=_owner_data_agent_agent_operation_contracts.operation_sources(action,operation['arguments'])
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

def capture_operation_binding(context,action,arguments, *, frame=None, request_origin=None):
    if not _owner_data_agent_agent_operation_contracts.operation_requested(action,arguments):return None
    spec=_owner_data_agent_agent_operation_contracts.operation_spec(action,arguments);args=spec["arguments"]
    before={"session_id":context.session_id,"operation":spec}
    if action in _owner_data_agent_agent_operation_contracts.RECORD_OPERATIONS or action in _owner_data_agent_agent_operation_contracts.BUSINESS_OPERATIONS:
        from data_agent.agent.publication.contracts import fields, text, _require_digest
        fields(request_origin, {'source_message_ref', 'source_request_sha256'})
        text(request_origin['source_message_ref'], limit=128)
        _require_digest(request_origin['source_request_sha256'], 'operation_record_origin', '原请求摘要须为准确 SHA。')
    if action in _owner_data_agent_agent_operation_contracts.RECORD_OPERATIONS:
        before.update(request_origin, record_kind=_owner_data_agent_agent_operation_contracts.RECORD_OPERATIONS[action][0],
                      permission_scope='current_session_analysis_record')
    elif action in _owner_data_agent_agent_operation_contracts.TASK_OPERATIONS:
        from data_agent.session.task_manager import task_manager
        import json
        updates=(json.loads(args['updates']) if action=='task_update' and args.get('updates')
                 else [{'task_id':args.get('task_id')}])
        ids=[row.get('task_id') for row in updates if isinstance(row,dict) and type(row.get('task_id')) is int and row['task_id']>0]
        project=context.project_name or ''
        with task_manager.authority_guard():
            before.update(permission_scope='current_session_tasks',project_name=project,
                existing_task_ids=[row['id'] for row in task_manager.list_for_scope(context.session_id,project)],
                tasks_before=[task_manager.get_for_scope(tid,context.session_id,project) for tid in ids])
    elif action in _owner_data_agent_agent_operation_contracts.PROGRAM_OPERATIONS:
        before.update(code_sha256=digest(args['code']),permission_scope='current_session_python',
            source_data_identities={name:context.workspace._publication_data_identity(name) for name in args['inputs']})
    elif action in _owner_data_agent_agent_operation_contracts.BUSINESS_OPERATIONS:
        before.update(source_message_ref=request_origin['source_message_ref'],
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
                for name in _owner_data_agent_agent_operation_contracts.operation_sources(action,args)}
    elif action in _owner_data_agent_agent_operation_contracts.INPUT_OPERATIONS:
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
    elif action in _owner_data_agent_agent_operation_contracts.DATASET_OPERATIONS:
        names=_owner_data_agent_agent_operation_contracts.operation_sources(action,args)
        identities={n:context.workspace._publication_data_identity(n) for n in names}
        if any(not identity for identity in identities.values()):raise ContractError("operation_source","操作来源没有当前身份。")
        before.update(source_data_identities=identities,existing_objects=list(context.workspace._bound_upload_inventory()),permission_scope="current_task_dataset")
    elif action in _owner_data_agent_agent_operation_contracts.CONVERSATION_OPERATIONS:
        from data_agent.tools.report import _conversation_source,_conversation_reports_root
        from data_agent.session.history import list_artifacts
        if args.get("reply_target")=="current_answer":
            before.update(source_reply=None,reports_root=str(_conversation_reports_root(context.session_id)),
                existing_artifact_paths=[r["path"] for r in list_artifacts(context.session_id)],permission_scope="current_session_reply_export")
        else:
            _,source=_conversation_source(context.session_id,args["include_charts"])
            before.update(source_snapshot=source,reports_root=str(_conversation_reports_root(context.session_id)),existing_artifact_paths=[r["path"] for r in list_artifacts(context.session_id)],permission_scope="current_session_conversation_export")
    elif action in _owner_data_agent_agent_operation_contracts.FILE_OPERATIONS:
        path=_operation_path(action,args)
        before.update(object_before=dict(_file_state(path),path=str(path.resolve())),permission_scope="existing_safe_file_path")
        if action=="edit_file" and path.is_file():
            content=path.read_text(encoding="utf-8")
            before["expected_sha256"]=digest(content.replace(args["old_text"],args["new_text"],1)) if content.count(args["old_text"])==1 else None
        elif action=="write_file":before["expected_sha256"]=digest(args["content"])
    elif action in _owner_data_agent_agent_operation_contracts.MEMORY_OPERATIONS:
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
    elif action in _owner_data_agent_agent_operation_contracts.KNOWLEDGE_OPERATIONS:
        library,root=_global_knowledge_target()
        with library.db.connect() as conn:
            existing_ids=[r["id"] for r in conn.execute("SELECT id FROM knowledge_items ORDER BY id")]
        before.update(object_before={"root":str(root),"database_path":str(library.db.path.resolve()),"existing_ids":existing_ids},
                      expected_sha256=digest(args["content"]),permission_scope="configured_global_knowledge")
    elif action in _owner_data_agent_agent_operation_contracts.MCP_CONFIG_OPERATIONS:
        from data_agent.mcp.config import mcp_config_state
        from data_agent.config import get_config
        before.update(object_before=mcp_config_state(get_config().global_mcp_config_path), permission_scope="configured_global_mcp")
    elif action in _owner_data_agent_agent_operation_contracts.RULE_OPERATIONS:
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





def resolve_operation_effect(*,session_id,receipt_id):
    return _operation_effect(*load_receipt_result(session_id=session_id, receipt_id=receipt_id, operation=True))


def capture_task_result_binding(context,action,result):
    """Actual post-call source state, stored on the same immutable receipt."""
    from data_agent.session.task_manager import task_manager
    if not isinstance(result,dict):raise ContractError('operation_task','任务操作没有结构化实际结果。')
    rows=result.get('tasks',[result])
    if not isinstance(rows,list) or not rows or any(not isinstance(row,dict) or type(row.get('id')) is not int for row in rows):
        raise ContractError('operation_task','任务操作缺少准确int对象。')
    ids=[row['id'] for row in rows];project=context.project_name or ''
    with task_manager.authority_guard():
        own=task_manager.list_for_scope(context.session_id,project)
        return {'session_id':context.session_id,'project_name':project,'visible_ids':[row['id'] for row in own],
            'tasks':[task_manager.get_for_scope(tid,context.session_id,project) for tid in ids]}


def task_approved_operation(context, receipt):
    """Read the approved historical operation without comparing to current task state."""
    proof = receipt.get('task_action_binding')
    if proof is None:
        return None
    from data_agent.agent.publication.facts import read_authorization_record
    from data_agent.agent.operation_contracts import resolve_task_result_bindings, operation_spec
    root = next((r for r in context.analysis_state.answer_requirements if r['id'] == receipt.get('request_requirement_id')), None)
    def reject():
        raise ContractError('operation_task_origin', '任务效果没有准确原 C14 动作及前序原件。')
    if root is None or not isinstance(root.get('execution_authorization'), dict):
        reject()
    record = read_authorization_record(context.session_id, root, root['execution_authorization']['binding'])
    if (record is None or record['status'] != 'decided' or proof.get('request_id') != root.get('source_message_ref')
            or proof.get('authorization_digest') != record['input_digest'] or proof.get('slot') not in record['allowed_contracts']
            or proof.get('actual_call_id') != receipt.get('tool_call_id')):
        reject()
    frozen = record['request_original']['input']['proposed_actions'][proof['slot']]
    if frozen.get('call_id') != proof.get('approved_call_id') or frozen['name'] != receipt['tool_name']:
        reject()
    originals = {}
    read_receipts = set()
    for source in receipt.get('task_result_bindings', []):
        if source['producer_receipt_id'] in read_receipts:
            continue  # Several argument paths may reference the one original.
        read_receipts.add(source['producer_receipt_id'])
        original = load_receipt_result(session_id=context.session_id, receipt_id=source['producer_receipt_id'], operation=True)
        producer = original[1]
        if producer.get('request_requirement_id') != root['id']:
            reject()
        _operation_effect(*original)
        originals.setdefault(producer.get('task_action_binding', {}).get('approved_call_id'), []).append((producer, original[2]))
    args, restored = resolve_task_result_bindings(record, frozen, originals)
    if restored != receipt.get('task_result_bindings', []):
        reject()
    if {'action': frozen['action']['action'], 'arguments': args} != operation_spec(receipt['tool_name'], receipt['arguments']):
        reject()
    return {'operation': deepcopy(frozen['action']), 'call_id': frozen['call_id']}


def _task_effect(context,receipt,result,binding,before,args):
    import json,re
    action=receipt['tool_name'];session=context.session_id;project=context.project_name or ''
    if task_approved_operation(context,receipt) is None:
        raise ContractError('operation_task_origin', '任务效果缺少原准确 C14 动作身份。')
    def reject():raise ContractError('operation_task','实际任务、命名空间、实例或请求更新与前后原件不一致。')
    after=receipt.get('task_result_state')
    if (before.get('permission_scope')!='current_session_tasks' or before.get('project_name')!=project
            or not isinstance(after,dict) or after.get('session_id')!=session or after.get('project_name')!=project):reject()
    rows=result.get('tasks',[result]);old=before.get('tasks_before',[])
    if (not isinstance(rows,list) or not rows or any(not isinstance(row,dict) for row in rows)
            or len(rows)!=len(after.get('tasks',[]))):reject()
    if action=='task_create':
        expected=json.loads(args['tasks']) if args.get('tasks') else [args]
        if not isinstance(expected,list) or len(expected)!=len(rows) or len({row.get('id') for row in rows})!=len(rows):reject()
        if set(after['visible_ids'])-set(before['existing_task_ids'])!={row.get('id') for row in rows}:reject()
    else:
        expected=(json.loads(args['updates']) if action=='task_update' and args.get('updates') else [args])
        if len(expected)!=len(rows) or len(old)!=len(rows):reject()
    summaries={};gaps=[];observed={};initial={};final={}
    last={row.get('id'):index for index,row in enumerate(rows)}
    for row,state in zip(rows,after['tasks']):
        tid=row.get('id')
        if tid in final and final[tid]!=state:reject()
        final[tid]=state
    for index,(row,state,proposal) in enumerate(zip(rows,after['tasks'],expected)):
        tid=row.get('id')
        if type(tid) is not int or tid<=0:reject()
        previous=None
        if action!='task_create':
            if tid in initial and initial[tid]!=old[index]:reject()
            initial[tid]=old[index]
            previous=observed.get(tid,old[index])
        if action=='task_create':
            if tid in before['existing_task_ids'] or row.get('subject')!=proposal.get('subject','') or row.get('status')!='pending':reject()
            fields = _owner_data_agent_agent_operation_contracts.ordinary_task_creation_fields(
                args, project, proposal if args.get('tasks') else None)
            if (row.get('description', '') != proposal.get('description', '')
                    or any(row.get(key) != value for key, value in fields.items() if value is not None)):
                gaps.append('实际任务字段未完整实现原创建请求。')
        elif not isinstance(previous,dict) or proposal.get('task_id')!=tid or previous.get('id')!=tid:reject()
        deleted=action=='task_update' and proposal.get('status')=='deleted'
        actual=previous if deleted else row
        if (actual.get('session_id')!=session or project and actual.get('project_name')!=project
                or not isinstance(actual.get('instance_id'),str) or re.fullmatch('[0-9a-f]{32}',actual['instance_id']) is None):reject()
        if deleted:
            if row!={'id':tid,'status':'deleted'} or state is not None:reject()
        else:
            physical={k:v for k,v in row.items() if k!='task'}
            if last[tid]==index and physical!=state:reject()
            if action!='task_create' and previous.get('instance_id')!=row['instance_id']:reject()
        if action=='task_get' and row!=previous:reject()
        if action=='task_update' and not deleted:
            from data_agent.agent.operation_contracts import task_update_fields, task_json_value
            changes=task_update_fields(proposal,batch=bool(args.get('updates')))
            for argument,field in [('addBlocks','blocks'),('addBlockedBy','blockedBy')]:
                requested=task_json_value(proposal.get(argument))
                if requested is not None:
                    changes[field]=sorted(set(previous.get(field,[])+requested))
            if 'blocks' in changes:changes['blocks']=sorted(changes['blocks'])
            if 'blockedBy' in changes:changes['blockedBy']=sorted(changes['blockedBy'])
            if any((sorted(row.get(key,[])) if key in {'blocks','blockedBy'} else row.get(key))!=value for key,value in changes.items()):
                gaps.append('实际任务状态或字段未完整实现请求更新。')
        observed[tid]=None if deleted else physical
        summaries[tid]={'id':tid,'instance_id':actual['instance_id'],'subject':actual.get('subject',''),
            'status':row['status'],'result_summary':row.get('result_summary','')}
    identity={'ids':list(summaries),'tasks':list(summaries.values()),'sha256':digest(encode(rows))}
    extra={'details':{'tasks':deepcopy(rows),'boundary':'仅证明本次任务操作及当时状态；后续当前状态须重新读取。'}}
    if gaps:extra['completion_gap']={'status':'evidence_insufficient','reason':' '.join(dict.fromkeys(gaps))}
    return {'kind':'task','name':'本会话任务','identity':identity},extra

def _operation_effect(context, receipt, result, binding):
    session_id, receipt_id = context.session_id, receipt["id"]
    action=receipt["tool_name"]
    if action in _owner_data_agent_agent_operation_contracts.INPUT_OPERATIONS | _owner_data_agent_agent_operation_contracts.DATASET_OPERATIONS:
        from data_agent.agent.publication.facts import _source_operation_effect
        return _source_operation_effect(context, receipt, result, binding)
    if not _owner_data_agent_agent_operation_contracts.operation_requested(action,receipt["arguments"]):return None
    spec = _owner_data_agent_agent_operation_contracts.operation_spec(action, receipt['arguments'])
    before = _owned_facts._operation_origin(context, receipt, spec)
    if not isinstance(result,dict):raise ContractError("operation_result","操作结果必须结构化。")
    args=spec["arguments"];extra={}
    if action in _owner_data_agent_agent_operation_contracts.CONVERSATION_OPERATIONS and args.get("reply_target")=="current_answer" and result.get("status")=="deferred":
        if before.get("permission_scope")!="current_session_reply_export" or before.get("source_reply") is not None:
            raise ContractError("operation_reply","Deferred current report has an invalid original binding.")
        return None
    if action in _owner_data_agent_agent_operation_contracts.TASK_OPERATIONS:
        obj,extra=_task_effect(context,receipt,result,binding,before,args)
    elif action in _owner_data_agent_agent_operation_contracts.RECORD_OPERATIONS:
        import json
        from pathlib import Path
        from data_agent.config import get_config
        from data_agent.session.history import list_artifacts
        from data_agent.agent.publication.facts import verify_record_request_origin
        kind,id_key=_owner_data_agent_agent_operation_contracts.RECORD_OPERATIONS[action]
        prefix='sessions/'+session_id+'/'
        saved=result.get('saved','')
        if (before.get('permission_scope')!='current_session_analysis_record' or before.get('record_kind')!=kind
                or result.get('type')!=kind or not isinstance(saved,str) or not saved.startswith(prefix+'analysis_flow/')):
            raise ContractError('operation_record','保存结果没有同会话、同类型的实际记录原件。')
        verify_record_request_origin(context, receipt, before)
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
    elif action in _owner_data_agent_agent_operation_contracts.PROGRAM_OPERATIONS:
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
    elif action in _owner_data_agent_agent_operation_contracts.BUSINESS_OPERATIONS:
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
                    loads=[r for r in state.tool_receipts if r['id']==load_id and r['tool_name'] in _owner_data_agent_agent_operation_contracts.INPUT_OPERATIONS
                           and current_ids.intersection(r.get('requirement_ids', []))]
                    loaded=resolve_operation_effect(session_id=session_id,receipt_id=load_id) if len(loads)==1 else None
                    valid=bool(loaded and proof['old_identity']==before.get('business_source_identities',{}).get(owner_id,{}).get(args['data'])
                        and loaded['action'] in _owner_data_agent_agent_operation_contracts.INPUT_OPERATIONS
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
                valid=valid and set(identities)==set(_owner_data_agent_agent_operation_contracts.operation_sources(action,args)) and all(
                    identity and context.workspace._receipt_identity_matches(name,identity)
                    and result['hypothesis_set']['source_data_identity']==identity for name,identity in identities.items())
        if not valid:raise ContractError('operation_business_state','实际业务变更与原记录不符。')
        obj={'kind':'business_task','name':owner['original_text'],'identity':{'business_requirement_id':owner_id,'change_sha256':digest(encode(proof))}}
        extra={'details':{'status':result['status'],'source_message_ref':source,'boundary':'仅证明此项原业务状态变更；不提供数据统计或专业验证。'}}
        if action=='propose_hypotheses':
            extra['details']['candidates']=[{'statement':h['claim'],'status':h['status']} for h in result['hypothesis_set']['hypotheses']]
    elif action in _owner_data_agent_agent_operation_contracts.CONVERSATION_OPERATIONS:
        obj,extra=_resolve_conversation_effect(session_id,args,before,result)
    elif action in _owner_data_agent_agent_operation_contracts.FILE_OPERATIONS:
        path=_operation_path(action,args);current=_file_state(path)
        if str(path.resolve())!=before["object_before"]["path"] or current["sha256"]!=before.get("expected_sha256") or not current["exists"] or result.get("sha256")!=current["sha256"]:
            raise ContractError("operation_file","实际文件字节与执行前参数或原回执不一致。")
        from data_agent.tools.file_ops import _safe_path
        if _safe_path(result["path"]).resolve()!=path.resolve():raise ContractError("operation_target","文件结果引用与实际对象不同。")
        obj={"kind":"file","name":result["path"],"identity":current}
    elif action in _owner_data_agent_agent_operation_contracts.MEMORY_OPERATIONS:
        obj,extra=_resolve_memory_effect(session_id,action,args,before,result)
    elif action in _owner_data_agent_agent_operation_contracts.KNOWLEDGE_OPERATIONS:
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
    elif action in _owner_data_agent_agent_operation_contracts.MCP_CONFIG_OPERATIONS:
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
    elif action in _owner_data_agent_agent_operation_contracts.RULE_OPERATIONS:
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
    return _owner_data_agent_agent_operation_contracts._effect_record(session_id, receipt_id, spec, obj, before, binding, extra)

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


def capture_execution_binding(loop, tool_name: str = "", arguments: dict | None = None, *, capture_operation: bool = True) -> dict:
    """Capture the host plan and scope before a tool can advance the DAG."""
    from copy import deepcopy
    from data_agent.tools.registry import registry
    scope = loop.context.workspace_scope
    state = loop.context.analysis_state
    plan = (getattr(state, "analysis_plan", None) or {})
    step = next((s for s in plan.get("method_plan", [])
                 if scope is not None and scope.active and s.get("step_id") == scope.step_id), {})
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    names = (() if tool_name in {"load_data","reload_data","load_sql","read_file","list_files","list_skills","list_mcp_servers"} else loop.context.workspace.list_datasets() if tool_name == "list_data" else scope.allowed_datasets if scope is not None and scope.active
             else loop.context.workspace.list_datasets() if tool_name in {"run_python","interpret_dataset"}
             else dataset_arguments_for_tool(registry, tool_name, arguments or {}))
    catalog = loop.context.workspace._publication_catalog_result() if tool_name == "list_data" else None
    from data_agent.tools.file_ops import _capture_file_binding
    file_binding=_capture_file_binding(loop.context,tool_name,arguments or {}) if tool_name in {"read_file","list_files"} else None
    from data_agent.tools.skill_tools import _capture_skills_binding
    skills_binding=_capture_skills_binding(loop.context) if tool_name=="list_skills" else None
    from data_agent.tools.mcp_tools import _capture_mcp_catalog_binding
    mcp_binding=_capture_mcp_catalog_binding(loop.context) if tool_name=="list_mcp_servers" else None
    inputs = {name: identity for name in names
              if (identity := loop.context.workspace.get_data_identity(name))}
    from data_agent.agent.operation_contracts import RECORD_OPERATIONS, BUSINESS_OPERATIONS
    capture_options = {'frame': loop._active_request_frame} if tool_name in {'load_data', 'reload_data'} else {}
    if capture_operation and tool_name in RECORD_OPERATIONS.keys() | BUSINESS_OPERATIONS:
        from data_agent.agent.request_context import current_request_message
        from data_agent.agent.publication.contracts import digest
        frame = loop._active_request_frame
        if frame is not None:
            original = {'request_id': frame.request_id, 'content': frame.source_span()['text']}
        else:
            from data_agent.session.history import load_canonical_history
            original = current_request_message(loop.session_id, load_canonical_history(loop.session_id).messages)
        capture_options['request_origin'] = {'source_message_ref': original['request_id'],
                                            'source_request_sha256': digest(original['content'])}
    operation=capture_operation_binding(loop.context,tool_name,arguments or {},**capture_options) if capture_operation else None
    if operation is not None and tool_name=='withdraw_current_analysis':
        from data_agent.tools.analysis_flow import _withdrawal
        frame=loop._active_request_frame
        request=next(r for r in state.answer_requirements if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
        owner=next(r for r in state.answer_requirements if r['id']==request['business_request']['owner_id'])
        operation['withdrawal']=_withdrawal(loop,frame,owner,(arguments or {}).get('scope'))[1]
    plan_locator = None
    try:
        admission = getattr(loop, "_native_admission_state", None)
        if (type(admission) is tuple and len(admission) == 3
                and admission[0] is loop._active_request_frame
                and loop._active_request_frame is not None and type(admission[2]) is dict):
            metadata = admission[2].get("_formal_plan_artifact")
            if (type(metadata) is dict and step
                    and metadata.get("plan_id") == plan.get("id")
                    and metadata.get("plan_sha256") == plan.get("plan_sha256")
                    and metadata.get("step_id") == step.get("step_id")
                    and metadata.get("method") == tool_name
                    and metadata.get("method_parameters") == (arguments or {})):
                locator = metadata.get("locator")
                prefix = "sessions/" + loop.session_id + "/analysis_flow/af_"
                if (type(locator) is dict and set(locator) == {"id", "path", "type", "sha256"}
                        and all(type(locator[key]) is str for key in locator)
                        and locator["type"] == "analysis_plan"
                        and locator["id"].startswith("artifact_") and len(locator["id"]) == 33
                        and all(c in "0123456789abcdef" for c in locator["id"][9:])
                        and locator["path"].startswith(prefix) and locator["path"].endswith(".json")
                        and len(locator["path"][len(prefix):-5]) == 40
                        and all(c in "0123456789abcdef" for c in locator["path"][len(prefix):-5])
                        and locator["sha256"].startswith("sha256:") and len(locator["sha256"]) == 71
                        and all(c in "0123456789abcdef" for c in locator["sha256"][7:])):
                    plan_locator = {key: locator[key] for key in ("id", "path", "type", "sha256")}
    except Exception:
        # Only optional new in-memory locator metadata; original binding
        # construction and all original guards above remain outside.
        plan_locator = None
    return deepcopy({
        **({"plan_artifact_locator": plan_locator} if plan_locator is not None else {}),
        **({"producer_binding":{"session_id":loop.session_id,"tool_name":tool_name,"arguments":deepcopy(arguments or {})}} if tool_name=="create_chart" else {}),
        **({"operation_binding":operation} if operation is not None else {}),
        **({"catalog_binding":catalog["binding"]} if catalog is not None else {}),
        **({"file_binding":file_binding} if file_binding is not None else {}),
        **({"skills_binding":skills_binding} if skills_binding is not None else {}),
        **({"mcp_binding":mcp_binding} if mcp_binding is not None else {}),
        "input_data_identities": catalog["data_identities"] if catalog is not None else inputs,
        "plan_id": plan.get("id", ""),
        "plan_sha256": plan.get("plan_sha256", ""),
        "step_id": step.get("step_id", ""),
        "task_id": scope.task_id if step else 0,
        "task_plan_id": scope.plan_id if step else "",
        "scope_fingerprint": catalog["binding"]["scope_fingerprint"] if catalog is not None else scope.fingerprint if scope is not None else "",
        "requirement_ids": step.get("requirement_ids", []),
        "required_delivery_ids": [d["id"] for d in step.get("required_deliveries", [])],
        "execution_deliveries": step.get("required_deliveries", []),
    })


def receipt_data_provenance(context, tool_name, args, structured_data, input_identities):
    """Bind actual post-dispatch reads/outputs to the captured input versions.

    Replaces per-tool source interpretation in Loop's receipt writer; no new
    plan, permission or business membership is acquired from these observations.
    """
    from data_agent.agent.operation_contracts import OPERATION_TOOLS, DATASET_OPERATIONS
    nondata_operation=tool_name in OPERATION_TOOLS-DATASET_OPERATIONS
    dataset_refs = [
        str(args[key])
        for key in ("name", "data", "source", "other_name", "save_as")
        if not nondata_operation and isinstance(args.get(key), str) and args[key].strip()
    ]
    if tool_name == "list_data":
        dataset_refs.extend(input_identities)
    if tool_name=="transform_data":
        from data_agent.tools.data_transform import _transform_sources
        dataset_refs.extend(_transform_sources(args))
    if tool_name in {"load_data","reload_data","load_sql"}:
        dataset_refs.append(args.get("name","main"))
    if isinstance(args.get("datasets"), str):
        dataset_refs.extend(name.strip() for name in args["datasets"].split(",") if name.strip())
    actual_reads = (structured_data or {}).get("dataset_reads") if tool_name in {"run_python","interpret_dataset"} else None
    if isinstance(actual_reads, list):
        dataset_refs.extend(name for name in actual_reads if isinstance(name, str) and name)
    if isinstance(structured_data, dict):
        for key in ("dataset", "derived_dataset"):
            if isinstance(structured_data.get(key), str):
                dataset_refs.append(structured_data[key])
    dataset_refs = list(dict.fromkeys(dataset_refs))
    identities = {
        name: context.workspace.get_data_identity(name) for name in dataset_refs
        if context.workspace.get_data_identity(name)
    }
    for name in dataset_refs:
        expected = input_identities.get(name)
        if expected:
            if context.workspace._receipt_identity_matches(name, expected):
                identities[name] = expected
            else:
                identities.pop(name, None)
    if isinstance(actual_reads, list):
        captured = input_identities if tool_name=="interpret_dataset" else structured_data.get("dataset_read_identities") or {}
        identities = {name: captured[name] for name in actual_reads
                      if isinstance(name, str) and isinstance(captured.get(name), dict)
                      and context.workspace._receipt_identity_matches(name, captured[name])}
    return dataset_refs, identities
