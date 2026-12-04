"""Bind request frames to actual tool dispatch and its frozen execution original."""

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import hashlib

from data_agent.agent.publication.contracts import ContractError, digest, encode, strict_loads
from data_agent.config import get_config

MAX_RESULT_BYTES = 8_000_000

_owner = ContextVar("main_response_owner", default=None)


@contextmanager
def bind_turn_owner(loop, frame):
    token = _owner.set((loop, frame))
    try:
        yield
    finally:
        _owner.reset(token)


def current_turn_owner():
    owner = _owner.get()
    if owner is None:
        raise ContractError("request_frame", "工具没有当前主响应归属。")
    return owner


def require_current_call(registry, name, params):
    loop, frame = current_turn_owner()
    frame.require_offered_tool(loop, registry, name)
    if name != 'tool_search':
        admission = getattr(loop, '_native_admission_state', None)
        dispatch = admission[2] if admission and len(admission) == 3 and admission[0] is frame else None
        definition = registry.get(name)
        try:
            matched=(isinstance(dispatch,dict) and dispatch.get('method')==name
                and dispatch.get('execution_binding_ref')
                and encode(definition.effective_arguments(dispatch.get('method_parameters',{})))==encode(definition.effective_arguments(params)))
        except (TypeError,ValueError,KeyError):
            matched=False
        if not matched:
            raise ContractError('execution_dispatch_binding', '实际执行须消费本次请求已保存的准确派发原件。')
        # Reuse the receipt owner's exact original reader before producer
        # effects too; a mutable in-memory ref alone is not a dispatch.
        try:
            load_execution_binding(loop.context,{**dispatch,'tool_name':name,
                'arguments':dispatch['method_parameters']})
        except (OSError,ValueError,KeyError,TypeError) as exc:
            if isinstance(exc,ContractError):raise
            raise ContractError('execution_dispatch_binding','实际派发原件不能读取或核定。') from exc
    # Dataset reach is the host grant already bound to this live context;
    # the admitted scope guard and each producer check their real inputs.

def load_execution_binding(context, receipt):
    """Verify the immutable original of this receipt's actual dispatch."""
    import json
    ref=receipt.get('execution_binding_ref')
    if not isinstance(ref,dict) or set(ref)!={'path','sha256'}:
        raise ContractError('execution_dispatch_binding','原回执缺少实际派发原件。')
    root = (get_config().sessions_resolved / context.session_id).resolve()
    path = (root / ref['path']).resolve()
    if (path.parent != root / 'tool_outputs' or not ref['path'].startswith('tool_outputs/')
            or path.stat().st_size > MAX_RESULT_BYTES):
        raise ContractError('execution_dispatch_binding','实际派发原件位置或大小无效。')
    raw=path.read_bytes()
    if 'sha256:'+hashlib.sha256(raw).hexdigest()!=ref['sha256']:
        raise ContractError('execution_dispatch_binding','实际派发原件已变化。')
    original=json.loads(raw)
    from data_agent.tools.registry import registry
    definition=registry.get(receipt.get('tool_name'))
    try:actual=definition.effective_arguments(receipt.get('arguments')) if definition is not None else None
    except (ValueError,TypeError):actual=None
    # Archived default-family receipts predate the opt-in field. Their
    # immutable dispatch has the same meaning as the current omitted value.
    if (actual is not None and isinstance(original, dict) and original.get('method') == 'curve_fitting'
            and 'families' not in original.get('method_parameters', {}) and actual.get('families') is None):
        actual.pop('families', None)
    if (not isinstance(original,dict) or original.get('session_id')!=context.session_id
            or original.get('method')!=receipt.get('tool_name')
            or actual is None or encode(original.get('method_parameters'))!=encode(actual)
            or any(encode(receipt.get(key))!=encode(value) for key,value in original.items())):
        raise ContractError('execution_parameter_binding','原回执与实际派发方法、参数、来源或权限不一致。')
    return original


def seal_execution_binding(loop,binding):
    """Retain the final pre-dispatch receipt original in existing output storage."""
    from data_agent.tools._utils import persist_detail
    binding=deepcopy(binding)
    binding.pop('execution_binding_ref',None)
    path=persist_detail(loop.session_id,'dispatch_'+digest(encode(binding)).removeprefix('sha256:'),binding)
    binding['execution_binding_ref']={'path':'tool_outputs/'+path.name,
        'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()}
    return binding


def admit_native_call(loop, frame, call, tool, arguments, *, on_input_preparation=None):
    """Bind this actual dispatch to the original request and its real outputs."""
    from data_agent.agent import request_context as _owned_request_context
    from data_agent.agent.confirmation import runtime as confirmation_runtime
    from data_agent.agent.delivery_contracts import normalize_delivery
    from data_agent.agent.execution_control import BudgetExceeded
    from data_agent.agent.operation_contracts import INPUT_OPERATIONS, operation_spec, operation_sources
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.tools.registry import registry
    from data_agent.agent.request_requirements import business_input_current, request_business_owners, independent_continuation
    if loop._interrupt_event.is_set():
        raise ContractError("cancelled", "本轮已取消。")
    frame.require_offered_tool(loop,registry,call.name)
    pre_scope = loop._AgentLoop__context_operation("refresh")
    if pre_scope.phase == 'error':
        raise ContractError(pre_scope.error_type or 'tool_scope', pre_scope.message)
    from data_agent.tools.registry import canonical_action_arguments
    canonical=canonical_action_arguments(loop.context,call.name,arguments)
    if canonical is not arguments:
        arguments.clear();arguments.update(canonical)
    errors = tool.argument_errors(arguments)
    if errors:
        raise ContractError('invalid_tool_arguments', encode(errors), path=errors[0]['path'],
                            fault_scope='call', recoverability='correct_proposal')
    # A request that only reads back already delivered members does not also
    # dispatch a new data computation for the same request.
    from data_agent.agent.publication.continuation_view import selected_prior_readback
    root = _owned_request_context.current_request_root(loop.context.analysis_state, loop.messages)
    if (root and root.get('business_request', {}).get('arguments', {}).get('readback') and arguments
            and dataset_arguments_for_tool(registry, tool.name, arguments) and selected_prior_readback(root)):
        from data_agent.tools.visualization import chart_redraw_reference
        if tool.name != 'create_chart' or not chart_redraw_reference(arguments):
            raise ContractError('prior_measurement_readback_only','本次只读回已交付成员，不再派发数据计算。',
                fault_scope='call',recoverability='correct_proposal')
    turn_state=getattr(loop.context,'turn_state',None)
    if tool.name not in {'start_analysis', 'continue_analysis', 'withdraw_current_analysis', 'replace_current_analysis_source'}:
        suspension = confirmation_runtime.confirmation_checkpoint(loop, scope=pre_scope)
        if suspension is not None:
            return suspension
    from data_agent.agent.publication.continuation_view import repeated_calculation_scope, reject_repeated_calculation
    repeated_scope = repeated_calculation_scope(loop,frame,tool,arguments)
    if repeated_scope is not None:
        from data_agent.agent.publication.snapshots import snapshot_for_turn
        reject_repeated_calculation(repeated_scope, snapshot_for_turn(loop).as_dict())
    source_version=loop._tool_source_version(tool.name,arguments)
    if turn_state is not None:turn_state.ensure_can_call(tool.name,arguments,source_version=source_version)
    binding=False
    continuation=None
    if tool.declare is not None:
        effective=tool.effective_arguments(arguments)
        declarations=tool.declare(loop.context,effective)
        root=_owned_request_context.ensure_request_root(loop)
        state=loop.context.analysis_state
        before={key:deepcopy(getattr(state,key)) for key in
            ('answer_requirements','requirement_revision','active_business_requirement_id','updated_at')}
        previous_ids=list(loop.context.turn_requirement_ids)
        input_retirement=None
        try:
            if tool.name in INPUT_OPERATIONS:
                if not callable(on_input_preparation):
                    raise ContractError('input_transaction_owner','Input preparation needs this invocation rollback owner.')
                # The same source owner that bounds read_file decides this read,
                # before the input transaction opens and before any bytes are read.
                user_args=deepcopy(arguments)
                if tool.name in {'load_data','reload_data'} and isinstance(user_args.get('source'),str):
                    from data_agent.tools.data_io import _resolve_source
                    from data_agent.tools.file_ops import require_readable_source
                    candidate=_resolve_source(user_args['source']) if not user_args['source'].startswith('upload:') else None
                    if candidate is not None:
                        # The input producer opens its own explicit version; only
                        # object ownership is decided before the transaction.
                        require_readable_source(candidate,user_args['source'],require_version=False)
                elif tool.name=='load_sql' and isinstance(user_args.get('connection_string'),str):
                    import sqlalchemy
                    url=sqlalchemy.engine.make_url(user_args['connection_string'])
                    if url.get_backend_name()=='sqlite' and url.database not in (None,'',':memory:'):
                        from pathlib import Path as _Path
                        from data_agent.tools.file_ops import require_readable_source
                        database=_Path(url.database).resolve()
                        if not database.is_file():
                            raise ContractError('sql_connection_not_granted',f'File not found: {database}',
                                fault_scope='call',recoverability='correct_proposal')
                        require_readable_source(database,str(database),
                            message='数据库文件不属于本会话已直授的数据来源。',code='sql_connection_not_granted',
                            require_version=False)
                sources=frame.admitted_sources(loop)
                input_retirement=loop.prepare_for_bound_upload()
                on_input_preparation(input_retirement,sources)
            if tool.name in {'start_analysis','continue_analysis','withdraw_current_analysis','replace_current_analysis_source'}:
                from data_agent.tools.analysis_flow import _business_owner
                if tool.name == 'start_analysis':
                    from data_agent.tools.analysis_flow import _start_source_identities
                    _start_source_identities(loop.context.workspace, effective['datasets'])
                with bind_turn_owner(loop,frame):
                    owner=root if tool.name=='start_analysis' else _business_owner(
                        data=arguments.get('data') if tool.name=='replace_current_analysis_source' else None,
                        task_id=arguments.get('task_id'))[2]
                if tool.name=='withdraw_current_analysis':
                    from data_agent.tools.analysis_flow import _withdrawal
                    _withdrawal(loop,frame,owner,arguments.get('scope'))
                if tool.name=='continue_analysis' and arguments.get('readback') is not None:
                    from data_agent.agent.publication.continuation_view import qualify_prior_readback
                    qualify_prior_readback(loop,frame,root,owner,arguments)
                transition={**deepcopy(operation_spec(tool.name,arguments)),'owner_id':owner['id'],'source_message_ref':frame.request_id}
                if tool.name=='continue_analysis' and independent_continuation(root,owner):
                    continuation=transition
                else:root['business_request']=transition
            owners=request_business_owners(state,root)
            names=set(dataset_arguments_for_tool(registry,tool.name,arguments))
            names.update(operation_sources(tool.name,arguments))
            if tool.name=='run_python':names.update(arguments.get('inputs',()))
            identities={name:loop.context.workspace._publication_data_identity(name) for name in names}
            if any(not identity for identity in identities.values()):
                raise ContractError('source_missing','实际来源版本不可核。',fault_scope='call',recoverability='correct_proposal')
            # This call must read the source version the request started with.
            # Loading tools define their own source-change semantics, and a
            # name this same frame rewrote is its own declared change.
            if tool.name not in INPUT_OPERATIONS | {'replace_current_analysis_source'}:
                import json as _json
                started=_json.loads(frame.sources_json) if frame.sources_json else {}
                rewritten=getattr(loop,'_frame_written_sources',set())
                if any(name not in rewritten and (name in started and started[name] != identity
                       or not loop.context.workspace._receipt_identity_matches(name, identity))
                       for name,identity in identities.items()):
                    raise ContractError('stale_request_source','请求期间来源版本发生变化。',
                        fault_scope='call',recoverability='correct_proposal')
            declaration = None
            if tool.name == 'curve_fitting':
                from data_agent.agent.confirmation.declared_measurements import bind_source_scale
                declaration = bind_source_scale(loop, effective, identities)
            if (identities or declarations) and (not owners or root.get('business_requirement_id')==root['id']
                               and not root.get('business_request') and not root.get('business_continuation')):
                # The canonical request and the host grant own this business.
                # No synthetic start tool, task or model-produced plan is required.
                from data_agent.tools.analysis_flow import _bind_business_request
                actual=root.setdefault('source_data_identities',{})
                for name,identity in identities.items():
                    original_input=any(r.get('tool_name') in INPUT_OPERATIONS
                        and r.get('request_requirement_id')==root['id']
                        and r.get('data_identities',{}).get(name)==identity for r in state.tool_receipts)
                    if original_input or not business_input_current(state,root,name,identity):
                        actual.setdefault(name,deepcopy(identity))
                if identities:root['business_scope']={'datasets':sorted(actual)}
                if not owners:_bind_business_request(loop,root,root)
                owners=request_business_owners(state,root)
            business_id=root.get('business_requirement_id',root['id'])
            invalid_inputs={}
            if root.get('business_continuation') and identities:
                invalid_inputs={owner['id']:{name for name,identity in identities.items()
                    if not business_input_current(state,owner,name,identity)} for owner in owners.values()}
                applicable=[owner for owner in owners.values() if not invalid_inputs[owner['id']]]
                if len(applicable)!=1:
                    if len(owners)!=1:
                        raise ContractError('business_source_binding','实际计算没有唯一的已登记业务来源。',recoverability='correct_proposal')
                    business_id=next(iter(owners))
                else:business_id=applicable[0]['id']
            if identities and tool.name!='replace_current_analysis_source':
                business=next((r for r in state.answer_requirements if r['id']==business_id),None)
                if business is not None and business_id not in invalid_inputs:
                    invalid_inputs[business_id]={name for name,identity in identities.items()
                        if not business_input_current(state,business,name,identity)}
                if business is None or invalid_inputs[business_id]:
                    retired={name for change in business.get('business_changes',[]) for name in change.get('invalidated_products',[])} if business else set()
                    if business is not None and invalid_inputs[business_id].intersection(retired):
                        raise ContractError('source_replacement_pending','旧派生对象依赖已替换来源，须基于新源重建。',recoverability='correct_proposal')
                    raise ContractError('business_source_binding','实际计算来源不属于当前业务版本。',recoverability='correct_proposal')
            outputs=[normalize_delivery(dict(d,requirement_id=business_id,label=tool.name+':'+str(i))) for i,d in enumerate(declarations)]
            root['uses_data']=root.get('uses_data',False) or bool(identities)
            state.requirement_revision+=1
            loop.context.requirement_revision=state.requirement_revision
            frame._validate_owner(loop)
            state.save()
        except BaseException:
            if input_retirement is not None:loop.rollback_bound_upload(input_retirement)
            for key,value in before.items():setattr(state,key,value)
            loop.context.turn_requirement_ids=previous_ids
            loop.context.requirement_revision=state.requirement_revision
            state.save(touch=False)
            raise
        binding={'requirement_ids':list(dict.fromkeys([root['id'],business_id])),
            'required_delivery_ids':[d['id'] for d in outputs],'execution_deliveries':outputs,
            'method':tool.name,'method_parameters':deepcopy(effective),'input_data_identities':identities}
        if declaration is not None:
            binding['source_scale_declaration'] = declaration
        frame.accept_admission(loop,{**binding,'_business_continuation':continuation})
        loop._prompt_cache_dirty=True
    if binding:loop._AgentLoop__context_operation('refresh')
    from data_agent.agent.operation_contracts import operation_targets
    try:targets=operation_targets(tool.name,tool.effective_arguments(arguments))
    except (TypeError,ValueError):targets=[]
    loop._grant_session_sources(write_targets=targets)
    try:loop._frame_written_sources.update(targets)
    except AttributeError:loop._frame_written_sources=set(targets)
    error=loop._current_execution_scope_guard(tool.name,arguments)
    if error:
        payload=strict_loads(error)
        raise ContractError(payload.get('error_type','tool_scope'),payload.get('error',error))
    if tool.input_fields is not None:
        declarations=binding.get('execution_deliveries',[]) if isinstance(binding,dict) else []
        suspension=loop._confirm_native_input_fields(tool,arguments,declarations,
            guarded_scope=loop.context.workspace_scope)
        if suspension is not None:return suspension
    from data_agent.agent.operation_effects import capture_execution_binding
    binding=seal_execution_binding(loop,capture_execution_binding(loop,tool.name,arguments,admission=binding))
    frame.accept_admission(loop,{**binding,'_business_continuation':continuation}
                           if continuation is not None else binding)
    return binding
