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


def capture_operation_binding(context,action,arguments, *, frame=None, request_origin=None, source_grants=None):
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
        state = context.analysis_state
        field = {'record_data_requirement':'data_requirements',
                 'record_analysis_spec':'analysis_spec','record_evidence_record':'evidence_records'}[action]
        value = getattr(state, field)
        before['analysis_preimage'] = {
            'field':field, 'goal':state.goal, 'stage':state.stage,
            **({'value':deepcopy(value)} if field == 'analysis_spec' else
               {'length':len(value), 'prefix_sha256':digest(encode(value))})}
    elif action in _owner_data_agent_agent_operation_contracts.PROGRAM_OPERATIONS:
        from data_agent.tools.sandbox import python_input_projections
        before['input_projections']=python_input_projections(context,args['inputs'],source_grants or {})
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
        before.update(source_data_identities=identities,existing_objects=list(context.workspace._bound_upload_inventory()),permission_scope="current_request_dataset")
    elif action in _owner_data_agent_agent_operation_contracts.CONVERSATION_OPERATIONS:
        from data_agent.tools.report import _conversation_source,_conversation_reports_root
        from data_agent.session.history import list_artifacts
        if args.get("reply_target")=="current_answer":
            before.update(source_reply=None,reports_root=str(_conversation_reports_root(context.session_id)),
                existing_artifact_paths=[r["path"] for r in list_artifacts(context.session_id)],permission_scope="current_session_reply_export")
        else:
            _,source=_conversation_source(context.session_id,args["include_charts"])
            before.update(source_snapshot=source,reports_root=str(_conversation_reports_root(context.session_id)),existing_artifact_paths=[r["path"] for r in list_artifacts(context.session_id)],permission_scope="current_session_conversation_export")
    else:
        raise ContractError("operation_action", "Unknown operation binding")
    return before





def resolve_operation_effect(*,session_id,receipt_id):
    return _operation_effect(*load_receipt_result(session_id=session_id, receipt_id=receipt_id, operation=True))


def _operation_effect(context, receipt, result, binding):
    session_id, receipt_id = context.session_id, receipt["id"]
    action=receipt["tool_name"]
    if action in _owner_data_agent_agent_operation_contracts.INPUT_OPERATIONS | _owner_data_agent_agent_operation_contracts.DATASET_OPERATIONS:
        from data_agent.agent.publication.facts import _source_operation_effect
        return _source_operation_effect(context, receipt, result, binding)
    if not _owner_data_agent_agent_operation_contracts.operation_requested(action,receipt["method_parameters"]):return None
    spec = _owner_data_agent_agent_operation_contracts.operation_spec(action, receipt['method_parameters'])
    before = _owned_facts._operation_origin(context, receipt, spec)
    if not isinstance(result,dict):raise ContractError("operation_result","操作结果必须结构化。")
    args=spec["arguments"];extra={}
    if action in _owner_data_agent_agent_operation_contracts.CONVERSATION_OPERATIONS and result.get("status")=="deferred":
        expected=('current_session_reply_export' if args.get('reply_target','conversation')=='current_answer' else 'current_session_conversation_export')
        if (before.get('permission_scope')!=expected or result.get('reply_target')!=args.get('reply_target','conversation')
                or args.get('reply_target','conversation')=='current_answer' and before.get('source_reply') is not None
                or args.get('reply_target','conversation')=='conversation' and not isinstance(before.get('source_snapshot'),dict)):
            raise ContractError("operation_reply","Deferred report has an invalid original binding.")
        return None
    if action in _owner_data_agent_agent_operation_contracts.RECORD_OPERATIONS:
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
        from data_agent.tools.sandbox import _output_type_matches,validate_python_input_views
        replay=result.get('replay',{});values=result.get('result_data')
        views=result.get('input_views',{});projections=before.get('input_projections',{})
        validate_python_input_views(projections,views,args['inputs'])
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
            'input_views':deepcopy(views),
            'boundary':'仅证明原代码在已冻结许可输入副本上的实际执行与输出；不证明数据统计或任意专业方法。'}}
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
    else:
        raise ContractError("operation_action", "Unknown operation effect")
    effect_before = {key:value for key,value in before.items() if key not in {'business_preimage','analysis_preimage'}}
    return _owner_data_agent_agent_operation_contracts._effect_record(session_id, receipt_id, spec, obj, effect_before, binding, extra)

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


def capture_execution_binding(loop, tool_name: str, arguments: dict, *, capture_operation: bool = True, admission: dict | None = None) -> dict:
    """Capture actual method, inputs and controlled effects before dispatch."""
    from data_agent.tools.registry import registry
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.agent.execution_authorization import permission_identity
    scope=loop.context.workspace_scope
    state=loop.context.analysis_state
    definition=registry.get(tool_name)
    if definition is None:raise ContractError('execution_dispatch_binding','实际派发没有当前真实工具定义。')
    args=definition.effective_arguments(arguments)
    names=set(dataset_arguments_for_tool(registry,tool_name,args))
    names.update(_owner_data_agent_agent_operation_contracts.operation_sources(tool_name,args))
    if tool_name=='run_python':names.update(args.get('inputs',()))
    if tool_name=='list_data':names.update(loop.context.workspace.list_datasets())
    catalog = loop.context.workspace._publication_catalog_result() if tool_name == "list_data" else None
    from data_agent.tools.file_ops import _capture_file_binding
    file_binding=_capture_file_binding(loop.context,tool_name,args) if tool_name in {"read_file","list_files"} else None
    from data_agent.tools.skill_tools import _capture_skills_binding
    skills_binding=_capture_skills_binding(loop.context) if tool_name=="list_skills" else None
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
    if capture_operation and tool_name in _owner_data_agent_agent_operation_contracts.PROGRAM_OPERATIONS:
        from data_agent.agent.execution_authorization import publication_output_scope
        current=publication_output_scope(loop)
        capture_options['source_grants']=current[1] if current else {}
    operation=capture_operation_binding(loop.context,tool_name,args,**capture_options) if capture_operation else None
    if operation is not None and tool_name=='withdraw_current_analysis':
        from data_agent.tools.analysis_flow import _withdrawal
        frame=loop._active_request_frame
        request=next(r for r in state.answer_requirements if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
        owner=next(r for r in state.answer_requirements if r['id']==request['business_request']['owner_id'])
        operation['withdrawal']=_withdrawal(loop,frame,owner,(arguments or {}).get('scope'))[1]
    offered=admission if isinstance(admission,dict) else {}
    if operation is not None and tool_name in BUSINESS_OPERATIONS:
        # The sealed dispatch is the existing pre-mutation transaction original.
        # Retain only fields this business transaction can change on prior
        # owners; no data/tool effects or full AnalysisState are copied.
        from data_agent.agent.analysis_state import BUSINESS_REWIND_FIELDS
        current = capture_options['request_origin']['source_message_ref']
        members = set(offered.get('requirement_ids', ()))
        request = next(row for row in state.answer_requirements
                       if row.get('request_root') and row.get('source_message_ref') == current)
        admission_state = getattr(loop, '_native_admission_state', None)
        continuation = (admission_state[2].get('_business_continuation')
            if admission_state and len(admission_state) == 3 and admission_state[0] is loop._active_request_frame else None)
        transition = continuation or request.get('business_request', {})
        if transition and transition.get('action') == tool_name:
            members.add(transition['owner_id'])
        prior = [row for row in state.answer_requirements
                 if row.get('source_message_ref') != current and (row['id'] in members
                     or row.get('business_requirement_id') in members)]
        operation['business_preimage'] = {
            **capture_options['request_origin'],
            'active_business_requirement_id': state.active_business_requirement_id,
            'requirements': [{'id':row['id'], 'fields':{
                key:deepcopy(row[key]) for key in BUSINESS_REWIND_FIELDS if key in row}} for row in prior]}
    if offered and (offered.get('method')!=tool_name or definition.effective_arguments(offered.get('method_parameters',{}))!=args):
        raise ContractError('execution_dispatch_binding','实际派发与准入的方法和参数不一致。')
    permission=permission_identity(loop)
    binding=deepcopy({
        'session_id':loop.session_id,'method':tool_name,'method_parameters':args,
        **({'execution_authorization_ref':permission['request_ref']} if permission else {}),
        **({'producer_binding':{'session_id':loop.session_id,'tool_name':tool_name,'arguments':args}} if tool_name=='create_chart' else {}),
        **({'operation_binding':operation} if operation is not None else {}),
        **({'catalog_binding':catalog['binding']} if catalog is not None else {}),
        **({'file_binding':file_binding} if file_binding is not None else {}),
        **({'skills_binding':skills_binding} if skills_binding is not None else {}),
        'input_data_identities':catalog['data_identities'] if catalog is not None else inputs,
        'scope_fingerprint':scope.fingerprint if scope else '',
        'requirement_ids':offered.get('requirement_ids',[]),
        'required_delivery_ids':offered.get('required_delivery_ids',[]),
        'execution_deliveries':offered.get('execution_deliveries',[])})
    if 'source_scale_declaration' in offered:
        binding['source_scale_declaration']=deepcopy(offered['source_scale_declaration'])
    frame=loop._active_request_frame
    request=next(r for r in state.answer_requirements
                 if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
    binding['request_requirement_id']=request['id']
    binding['requirement_ids']=list(dict.fromkeys([request['id']]+binding.get('requirement_ids',[])))
    return binding


def seal_execution_binding(loop,binding):
    """Retain the final pre-dispatch receipt original in existing output storage."""
    from data_agent.tools._utils import persist_detail
    from data_agent.agent.publication.contracts import digest,encode
    import hashlib
    binding=deepcopy(binding)
    binding.pop('execution_binding_ref',None)
    path=persist_detail(loop.session_id,'dispatch_'+digest(encode(binding)).removeprefix('sha256:'),binding)
    binding['execution_binding_ref']={'path':'tool_outputs/'+path.name,
        'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()}
    return binding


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
    # Keep the producer's actual read order. Add implicit bound sources only
    # when the producer does not return its own actual read set.
    if not isinstance(actual_reads,list):dataset_refs.extend(sorted(input_identities))
    dataset_refs = list(dict.fromkeys(dataset_refs))
    identities = {
        name: context.workspace._publication_data_identity(name) for name in dataset_refs
        if context.workspace._publication_data_identity(name)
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
