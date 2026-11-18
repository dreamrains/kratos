"""Public-input model and session fixtures shared by publication contract tests."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
from data_agent.agent.publication.contracts import digest, encode
from types import SimpleNamespace
from data_agent.agent.loop import AgentLoop as _NativeScopeLoop
_native_scope_guard = _NativeScopeLoop._current_task_scope_guard


def reference_slots(request):
    """Encode original evidence slots for the historical review fixtures."""
    from data_agent.agent.publication.audit import review_evidence_refs

    identities = dict.fromkeys(ref for part in request['parts'] for ref in review_evidence_refs(request, part))
    return {f'e{index}': ref for index, ref in enumerate(identities)}


def is_publication_review(system):
    """Recognize the declared review purpose, not incidental prose in main."""
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    return isinstance(system,str) and system==INSTRUCTIONS


def decode_review_request(messages):
    """Read the complete declared wire view without changing source choices."""
    import json
    return json.loads(messages[-1]['content'])


def public_request_original(view):
    """Read the whole original span from the actual offered public catalogue."""
    source = view['request_source']
    original = [span['text'] for span in source['spans'] if span['ref'] == source['message_ref']]
    assert len(original) == 1
    return source['message_ref'], original[0]


def kernel_request_frame(loop, tool_names, content='执行当前明确的测试操作；保持原来源、权限与确认约束。', *, proposed=()):
    """Canonical inputs for kernel tests; no model or execution bypass.

    Normal SDK/app fixtures still exercise their own request construction.
    This fixture deliberately does not refresh task scope: guard-race tests
    must observe the real pre/guard/post checkpoints, without setup reads.
    """
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.publication.turns import RequestFrame,ensure_request_root,request_source_view,public_request_source
    from data_agent.session.history import save_session
    from data_agent.tools.registry import tool_search
    import json
    if loop.context.analysis_state is None:
        loop.context.analysis_state=AnalysisSessionState(loop.session_id)
    if not any(m.get('role')=='user' and m.get('request_id') for m in loop.messages):
        loop._reset_turn_tracking()
        loop.messages.append({'role':'user','request_id':'kernel_original','content':content})
    if loop.context.turn_state is None:
        from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
        loop.context.turn_state=TurnExecutionState(ToolExecutionBudget(profile='analysis'))
    # The original canonical request must exist before any permission-aware
    # tool view is built. Kernel tests exercise other owners with an explicit
    # maximum-permission semantic oracle, through the same typed front call.
    # Normal SDK/app authors retain their own independent purpose branch.
    save_session(loop.messages,loop.session_id,extra_meta={"publication_schema":CURRENT_ANSWER_SCHEMA},merge_protect=False)
    loop._last_jsonl_idx=len(loop.messages)
    ensure_request_root(loop)
    from data_agent.agent.execution_authorization import authorization_needed,authorize_once
    if authorization_needed(loop) and proposed:
        from tests.support.execution_authorization import FixedAuthorizationClient
        oracle=FixedAuthorizationClient(permitted='all')
        auxiliary=loop.auxiliary_llm_client
        try:
            loop.auxiliary_llm_client=oracle
            authorize_once(loop, proposed=proposed)
        finally:
            loop.auxiliary_llm_client=auxiliary
        assert len(oracle.requests)==1
    offered={t['name'] for t in loop._tools_for_current_round()}
    for name in sorted(set(tool_names)-offered):
        result=tool_search(name)
        discovered = [t['name'] for t in json.loads(result)['tools']]
        assert name in discovered
        # Kernel tests begin after discovery; normal SDK tests execute the
        # actual search tool and populate this state themselves.
        turn = loop.context.turn_state
        turn.discovered_tools = list(dict.fromkeys([*turn.discovered_tools, *discovered]))
    loop._publication_request_source=request_source_view(loop)
    # This is explicitly a kernel frame, not an SDK witness. Supply the same
    # complete public source DTO without refreshing guarded task/data scope.
    loop._publication_request_view = {**getattr(loop, '_publication_request_view', {}),
        'model_view_schema': 'publication_model_view.v2',
        'request_source': public_request_source(loop._publication_request_source)}
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
    loop._active_request_frame=frame
    return frame


def kernel_response(loop, calls):
    """Bind a controlled kernel response with the same local frame binder."""
    from data_agent.llm.client import Response,bind_request_frame
    frame=kernel_request_frame(loop,[call.name for call in calls], proposed=calls)
    with bind_request_frame(frame):
        return Response(tool_calls=calls)

def native_tool_receipt(loop, route, name, arguments, _scope_guard=_native_scope_guard):
    """Cross-interface kernel fixture with real admission, never a fixture plan."""
    import json
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.turns import admit_native_call, bind_turn_owner
    from data_agent.agent.publication.contracts import ContractError
    from uuid import uuid4
    call=ToolCall('cross_interface_'+uuid4().hex,name,arguments)
    frame=kernel_request_frame(loop,[name], proposed=[call])
    before={r['id'] for r in loop.context.analysis_state.tool_receipts}
    if route=='automatic':
        loop.messages.append({'role':'assistant','content':'','tool_calls':[{'id':call.id,'type':'function',
            'function':{'name':name,'arguments':json.dumps(arguments,ensure_ascii=False)}}]})
        events=loop._invoke_tool(call,0,frame)
        message=next(m for m in reversed(loop.messages) if m.get('tool_call_id')==call.id)
        receipt=next((r for r in loop.context.analysis_state.tool_receipts if r['id'] not in before),None)
        if receipt:
            from data_agent.config import get_config
            import hashlib
            path=get_config().sessions_resolved/loop.session_id/receipt['detail_ref']['path']
            raw=path.read_bytes()
            assert 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
            data=json.loads(raw)
        else:
            suspension=next((event for event in events if event['type']=='suspended'),None)
            data=({'status':'suspended',**suspension} if suspension is not None
                  else json.JSONDecoder().raw_decode(message['content'])[0])
        return receipt['id'] if receipt else '',data
    with loop._input_preparation_transaction(frame, call) as (retain, finish):
        try:
            frame.validate_admission(loop)
            from data_agent.agent.execution_authorization import require_tool_permission
            require_tool_permission(loop,name,arguments)
            admission=admit_native_call(loop,frame,call,registry.get(name),arguments,
                on_input_preparation=retain)
            from data_agent.agent.loop import SuspendedForConfirmation
            if isinstance(admission,SuspendedForConfirmation):
                return '',{'status':'suspended',**loop._suspended_event(admission)}
            error=_scope_guard(loop,name,arguments)
            if error:return '',json.loads(error)
            definition = registry.get(name)
            if admission is not True and definition.input_fields is not None:
                declarations = admission.get('execution_deliveries', []) if isinstance(admission, dict) else []
                suspension = loop._confirm_native_input_fields(definition, arguments, declarations,
                    guarded_scope=loop.context.workspace_scope)
                if suspension is not None:
                    return '', {'status': 'suspended', **loop._suspended_event(suspension)}
            binding=loop._capture_tool_execution_binding(name,arguments)
            if isinstance(admission,dict):
                binding.update(plan_id='',plan_sha256='',step_id='',task_id=0,task_plan_id='',**admission)
            root=next(r for r in loop.context.analysis_state.answer_requirements
                if r.get('request_root') and r.get('source_message_ref')==frame.request_id)
            binding['request_requirement_id']=root['id']
            binding['requirement_ids']=list(dict.fromkeys([root['id']]+binding.get('requirement_ids',[])))
            with bind_turn_owner(loop,frame):
                result=(registry.get(name).func(**arguments) if route=='direct' else registry.execute(name,arguments))
            from data_agent.tools.registry import ToolResult
            result=ToolResult.from_str(result) if isinstance(result,str) else result
            data=result.data or json.loads(result.summary);summary=result.summary
            rid=loop._record_turn_tool_result(name,summary,arguments,call.id,data,execution_binding=binding)
            if rid:
                finish(rid)
            return rid,data
        except ContractError as error:
            return '',error.as_tool_error(phase='admission')


def native_operation_request(loop, content, tool_names, *, proposed=()):
    """Original canonical operation for kernel effect tests; no fixture plan."""
    from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
    from data_agent.agent.publication.turns import ensure_request_root
    loop._reset_turn_tracking()
    loop.context.turn_state=TurnExecutionState(ToolExecutionBudget(profile='analysis'))
    loop.messages.append({'role':'user','content':content,'request_id':'native_operation_'+str(len(loop.messages))})
    frame=kernel_request_frame(loop,tool_names,content,proposed=proposed)
    loop._publication_turn_id=frame.request_id
    if type(loop.client) is object:
        loop.client=_NativeProductModel('',None,None,{},[],expected_root_kind='operation')
    return ensure_request_root(loop)


def request(loop,content,delivery=None,kind="result",purposes=None,source_answer_id=None):
    # Every invocation appends a new canonical user message, hence owns a new
    # turn and one new audit budget. Persisted receipts and goals remain intact.
    loop._reset_turn_tracking()
    from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
    budget=deepcopy(loop.context.turn_state.budget) if loop.context.turn_state is not None else ToolExecutionBudget(profile='analysis')
    loop.context.turn_state=TurnExecutionState(budget)
    from data_agent.session.history import save_session
    from data_agent.session.history import load_canonical_history
    loop.messages.append({"role":"user","content":content,"request_id":"msg_runtime_"+str(len(loop.messages))})
    save_session(loop.messages,loop.session_id,extra_meta={"publication_schema":CURRENT_ANSWER_SCHEMA},merge_protect=False)
    loop._last_jsonl_idx=len(loop.messages)
    proposed={"op":"add","start":0,"end":len(content),"kind":kind}
    if purposes: proposed["purposes"]=purposes
    if source_answer_id: proposed["source_answer_id"]=source_answer_id
    specs=delivery if isinstance(delivery,list) else [delivery] if delivery else []
    if specs:
        from data_agent.agent.publication.deliveries import validate_business_scope
        for d in specs:validate_business_scope(d["scope"],required=True,operation=d["kind"]=="operation")
        proposed["business_scope"]=deepcopy(specs[0]["scope"]) if len(specs)==1 else {"datasets":sorted({n for d in specs for n in d["scope"].get("datasets",[])})}
    ids=update_requirements(loop.context.analysis_state,load_canonical_history(loop.session_id),loop.messages[-1]["request_id"],[proposed],expected_revision=loop.context.analysis_state.requirement_revision)
    if delivery:
        from tests.support.plan_inputs import declare_goal_deliveries
        declare_goal_deliveries(loop,[(ids[0],d["kind"],d["scope"]) for d in specs])
    loop.context.turn_intent=SimpleNamespace(intent_type="knowledge_qa" if kind=="knowledge" else "directed_analysis")
    loop._publication_turn_id="runtime_turn"
    loop.context.turn_requirement_ids=ids
    if type(loop.client) is object:
        # Isolated publication tests still use the same one typed review.
        # Fixed transport accepts wiring; each test retains its own original
        # numerical, scope, permission and missing-delivery oracle.
        loop.client = _NativeProductModel('', None, None, None, [])


def draft(snapshot):
    host=snapshot.as_dict()
    return encode({"schema":CURRENT_ANSWER_SCHEMA,"sections":[{"requirement_ids":[r["id"] for r in host["requirements"] if not r["withdrawn"]],"parts":[{"kind":"claim","ref":c["id"]} for c in host["claims"] if any(c["id"] in r.get("claim_ids",[]) for r in host["requirements"] if not r["withdrawn"])]}]})


class AppClient:
    """Fixture setup plus public-native proposals; no retired plan tool."""
    def __init__(self, loop, tool=None, args=None, *, authorization_permissions='all'):
        self.loop, self.tool, self.args, self.called = loop, tool, args, 0
        self.authorization_permissions=authorization_permissions
        self._permission_bad_requests=set()
        from data_agent.tools.data_io import _record_trust_workflow
        state = loop.context.analysis_state
        for name in loop.context.workspace.list_datasets():
            if not any(c.get('dataset') == name for c in state.dataset_contracts):
                _record_trust_workflow(session_id=loop.session_id, state=state, dataset=name,
                    df=loop.context.workspace.get(name), applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
        if tool == 'describe_dataset' and args is not None:
            args = dict(args, record_count=True, sum_columns=args.get('sum_columns', []))
        self.native = _NativeProductModel('回归描述变量间的条件关系，不证明因果。', None, tool, args, [],
            product_filters=([{'kind':'claim','tool':'describe_dataset','dataset':args['name'],'statistic':'rows'}]+[{'kind':'claim','tool':'describe_dataset','dataset':args['name'],'statistic':'sum','metric':metric} for metric in args.get('sum_columns',[])])
                if tool == 'describe_dataset' else None,authorization_permissions=authorization_permissions)
        if authorization_permissions=='none':
            self.native.tool=None
            self.native.actions=[]
            self.native.expected_root_kind='explanation'
            self.native.expected_result_available=True

    def chat_once(self,messages,system='',response_format=None,**kw):
        assert response_format=={'type':'json_object'}
        return self.chat(messages,system=system,**kw)
    def chat(self, *args, **kwargs):
        import json
        self.called += 1
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, *args, **kwargs)
        if _summary_response is not None:
            return _summary_response
        from tests.support.execution_authorization import is_authorization_request
        tools=kwargs.get('tools');system=kwargs.get('system') or ''
        if system.startswith('回答通用数据分析咨询或普通寒暄。只使用当前问题、通用知识'):
            from data_agent.llm.client import Response
            if not hasattr(self,'consultation_requests'):self.consultation_requests=[]
            self.consultation_requests.append(deepcopy({'messages':args[0] if args else kwargs['messages'],'system':system}))
            return Response(text=json.dumps({'answer':self.native.content,'needs_analysis':False},ensure_ascii=False))
        if (self.authorization_permissions=='none' and self.tool is not None
                and not is_authorization_request(tools) and not is_publication_review(system)):
            from data_agent.llm.client import Response,ToolCall
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            marker=public_request_original(view)[0]
            if marker not in self._permission_bad_requests:
                self._permission_bad_requests.add(marker)
                self.native.calls.append(self.tool)
                return Response(tool_calls=[ToolCall('original_bad_proposal',self.tool,deepcopy(self.args),
                    raw_arguments=json.dumps(self.args,ensure_ascii=False))])
            assert marker not in self.native.terminal_requests,'Fixed consultation terminal was rejected'
            self.native.terminal_requests.add(marker)
            return Response(tool_calls=[ToolCall('original_knowledge','submit_answer',
                {'content':[{'purpose':'knowledge','text':self.native.content}],'products':[]})])
        return self.native.chat(*args, **kwargs)

    def stream_chat_structured(self, *args, **kwargs):
        from data_agent.llm.client import StreamTextDelta, StreamComplete
        response = self.chat(*args, **kwargs)
        if response.text: yield StreamTextDelta(response.text)
        yield StreamComplete(response)


def intent_for_app(monkeypatch,kind,content,scope=None):
    from data_agent.agent.intent import TurnIntent
    mode="knowledge_qa" if kind=="knowledge" else "data_operation"
    result=TurnIntent(mode,"clear","data_loaded","execute","answer_directly" if kind=="knowledge" else "execute_operation",execution_readiness="ready")
    import data_agent.agent.intent as intent
    monkeypatch.setattr(intent,"plan_turn_intent",lambda *a,**kw:result)


class _NativeProductModel:
    """One public-only model fixture; never reads state, receipts or workspace."""
    def __init__(self,content,dataset,tool,args,specs,preparatory_calls=(),*,expected_result_available=None,business_datasets=None,expected_root_outcome='satisfied',expected_root_kind=None,terminal_content=None,batch_actions=False,product_filters=None,necessary_scope_proposal=None,authorization_permissions='all',reload_targets=()):
        self.content,self.dataset,self.tool,self.args,self.specs=content,dataset,tool,args,specs
        self.terminal_content=deepcopy(terminal_content)
        self.product_filters=deepcopy(product_filters)
        self.necessary_scope_proposal=deepcopy(necessary_scope_proposal)
        self.batch_actions=batch_actions
        self.coalesce_tools=frozenset()
        self.group_discoveries=set()
        self.authorization_permissions=authorization_permissions
        self.reload_targets=frozenset(reload_targets)
        self.authorization_requests=[]
        self.preparatory_calls=list(preparatory_calls)
        # Explicit fixture declarations now travel through the producer's
        # public arguments, rather than the retired public plan tool.
        from data_agent.tools.registry import registry
        def unit_args(name, arguments):
            arguments = dict(arguments)
            definition = registry.get(name)
            allowed = definition.argument_schema().get('properties', {}) if definition else {}
            dataset_name = arguments.get('name', arguments.get('data'))
            if name == 'describe_dataset':
                arguments.setdefault('record_count', True)
                sums = [metric for spec in specs if spec['kind']=='measurement'
                        and spec['scope'].get('datasets') == [dataset_name]
                        and spec['scope'].get('quantity') == 'sum'
                        for metric in spec['scope'].get('metrics', [])]
                if sums:arguments.setdefault('sum_columns', list(dict.fromkeys(sums)))
            for parameter in ('source_unit_columns', 'formula_unit_columns'):
                if parameter not in allowed or parameter in arguments:continue
                mapping = {}
                for spec in specs:
                    scope = spec['scope']
                    if scope.get('datasets') == [dataset_name]:
                        for metric, column in scope.get('parameters', {}).get(parameter, {}).items():
                            assert metric not in mapping or mapping[metric] == column
                            mapping[metric] = column
                if name == 'describe_dataset':
                    mapping = {m:c for m,c in mapping.items() if m in arguments.get('sum_columns', [])}
                if mapping:arguments[parameter] = mapping
            return arguments
        if tool:self.args = unit_args(tool, args)
        self.ticket=None;self.tickets={};self.calls=[];self.step=0
        self.loaded=False
        self.loaded_names = set()
        self.business_datasets = business_datasets
        self.actions=[(name, unit_args(name, arguments)) for name, arguments in self.preparatory_calls]
        if tool:self.actions.append((tool, self.args))
        self.audit_requests=[]
        self.expected_result_available = expected_result_available
        self.expected_root_outcome = expected_root_outcome
        self.expected_root_kind = expected_root_kind or ('operation' if specs and all(d['kind']=='operation' for d in specs)
            else 'result' if tool else 'explanation')
        operations={s.get('scope',{}).get('operation',{}).get('action') for s in specs}
        if self.product_filters is None and tool and self.expected_root_kind=='operation' and operations=={tool}:
            self.product_filters=[{'kind':'effect','action':tool}]
        standalone_operations = bool(specs) and all(d['kind']=='operation' and not d['scope'].get('datasets') for d in specs)
        self.bind_new_business = not standalone_operations and not any(name in {'start_analysis','continue_analysis','replace_current_analysis_source','withdraw_current_analysis'} for name,_ in self.actions)
        self.business_started = False
        self.terminal_requests = set()
        self.request_sources = []
    def observe_loaded_uploads(self, view):
        uploads = view.get('current_uploads', {}).get('uploads', [])
        def loaded(name, ticket):
            return bool(ticket) and any(u.get('dataset') == name and u.get('sha256') == ticket['sha256']
                and u.get('upload_id') == ticket['upload_id'] and u.get('filename') == ticket['filename'] for u in uploads)
        if self.ticket and self.dataset and loaded(self.dataset, self.ticket):
            self.loaded = True
        for name, ticket in getattr(self, 'tickets', {}).items():
            if loaded(name, ticket):
                self.loaded_names.add(name)

    @staticmethod
    def current_upload_source(view, ticket):
        # Cached tickets select the independent original fixture only. The
        # actual public current-request directory owns the executable source.
        rows=[u for u in view.get('current_uploads',{}).get('uploads',[])
              if isinstance(u,dict) and all(u.get(k)==ticket.get(k)
                  for k in ('upload_id','filename','sha256'))]
        assert len(rows)==1 and isinstance(rows[0].get('upload_id'),str) and rows[0]['upload_id'], 'Original upload is not uniquely offered by this actual request'
        return 'upload:'+rows[0]['upload_id']

    def observe_host_review(self, request):
        # Host provenance assertions are separate from the lean model view.
        if not hasattr(self,'host_review_requests'):self.host_review_requests=[]
        self.host_review_requests.append(deepcopy(request))
    def review_live(self, view):
        """Fixed transport verdicts. Test-specific semantics stay in the test."""
        from data_agent.llm.client import Response
        self.audit_requests.append(deepcopy(view))
        decisions = {}
        for slot, part in view['parts'].items():
            row = {'disposition': 'gap' if part['kind']=='request' and self.expected_result_available is False else 'accept',
                   'reason': '固定作者验证开放段传输'}
            if part['kind'] == 'hypothesis':
                row.update(disposition='accept',
                    relation=getattr(self,'hypothesis_relations',{}).get(part['text'],'unresolved'),
                    limitations=deepcopy(part.get('limitations',[])))
            decisions[slot] = row
        return Response(text=encode({'command':'submit_review', 'decisions': decisions}))

    def chat_once(self,messages,system='',response_format=None,**kw):
        assert response_format=={'type':'json_object'}
        return self.chat(messages,system=system,**kw)
    def chat(self,messages,system="",tools=None,**kw):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from data_agent.llm.client import Response,ToolCall
        import json
        from tests.support.execution_authorization import is_authorization_request,authorization_response
        if is_authorization_request(tools):
            request=json.loads(messages[-1]['content'])
            self.authorization_requests.append(deepcopy(request))
            return authorization_response(request,permitted=self.authorization_permissions)
        if is_publication_review(system):
            request=json.loads(messages[-1]['content'])
            from data_agent.agent.publication.live_review import PROTOCOL
            assert request.get('protocol')==PROTOCOL, 'Retired review requests cannot reach this author.'
            return self.review_live(request)
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
        self.original_request_source=deepcopy(view['request_source'])
        _, self.original_request=public_request_original(view)
        self.request_sources.append(deepcopy(self.original_request_source))
        self.observe_loaded_uploads(view)
        self.step+=1
        # Direct-client tests receive LLMClient's flat tool definitions; raw
        # transport tests receive the actual SDK function envelope.
        offered={(t['function'] if 'function' in t else t)['name'] for t in tools or []}
        pending_uploads = [(name, ticket) for name, ticket in getattr(self, 'tickets', {}).items()
            if name not in self.loaded_names and not any(
                upload.get('dataset') == name and upload.get('sha256') == ticket['sha256']
                and upload.get('upload_id') == ticket['upload_id']
                for upload in view.get('current_uploads', {}).get('uploads', []))]
        loading=bool(pending_uploads or self.ticket and self.dataset and not self.loaded)
        if pending_uploads:
            dataset_name, ticket = pending_uploads[0]
            name='reload_data' if dataset_name in self.reload_targets else 'load_data'
            if name=='reload_data':assert dataset_name in view.get('current_uploads',{}).get('prior_objects',[]), 'Original replacement target is not a current public prior object'
            args={'source':self.current_upload_source(view,ticket),'name':dataset_name}
        elif loading:
            name='reload_data' if self.dataset in self.reload_targets else 'load_data'
            if name=='reload_data':assert self.dataset in view.get('current_uploads',{}).get('prior_objects',[]), 'Original replacement target is not a current public prior object'
            args={'source':self.current_upload_source(view,self.ticket),'name':self.dataset}
        elif self.actions:
            name,args=self.actions[0]
        else:
            marker=(self.original_request_source['message_ref'],self.original_request)
            assert marker not in self.terminal_requests, 'Fixed native fixture terminal was rejected; no adaptive retry is configured.'
            self.terminal_requests.add(marker)
            content=(deepcopy(self.terminal_content) if self.terminal_content is not None else
                     [] if self.tool or not self.content else [{'purpose':'knowledge','text':self.content}])
            selected=public_product_slots(view,self.product_filters)
            return Response(tool_calls=[ToolCall('native_terminal','submit_answer',{'content':content,'products':selected})])
        if self.bind_new_business and not self.business_started and not loading and name not in {'load_data','reload_data','load_sql','list_data','ask_user_question'}:
            names = self.business_datasets or ([args['name']] if isinstance(args.get('name'),str) else
                     [args['data']] if isinstance(args.get('data'),str) else args.get('inputs',[]))
            if names:
                self.business_started = True
                self.calls.append('start_analysis')
                return Response(tool_calls=[ToolCall('native_start_'+str(self.step),'start_analysis',{'datasets':names})])
        missing = name if name not in offered else None
        if not loading and name in self.coalesce_tools:
            for candidate, _ in self.actions:
                if candidate not in self.coalesce_tools:
                    break
                if candidate not in offered:
                    missing = candidate
                    break
            if missing is not None:
                key = (self.original_request_source['message_ref'], missing)
                assert key not in self.group_discoveries, (missing, offered)
                self.group_discoveries.add(key)
        if missing is not None:
            assert 'tool_search' in offered, (missing,offered)
            self.calls.append('tool_search')
            return Response(tool_calls=[ToolCall('native_search_'+str(self.step),'tool_search',{'keyword':missing})])
        if loading:
            self.loaded=True
            self.loaded_names.add(args['name'])
        else:self.actions.pop(0)
        def scope_arguments(name,args):
            if name!='ask_user_question':return args
            authored=self.necessary_scope_proposal
            if args.get('necessary_scope'):
                try:authored=json.loads(args['necessary_scope'])
                except (ValueError,TypeError):return args
            if authored is None:return args
            # Only a test-author's explicit proposal gets positional public
            # references. Never derive intent from specs, tools or values.
            proposal=deepcopy(authored)
            source=view['request_source'];message_ref=source['message_ref']
            assert next(s['text'] for s in source['spans'] if s['ref']==message_ref)==self.original_request
            for part in proposal.get('choices',[proposal]):
                for result in part['results']:
                    if result['source_ref']=='$original_message':result['source_ref']=message_ref
                part['explicit_limit_refs']=[message_ref if r=='$original_message' else r for r in part['explicit_limit_refs']]
            self.necessary_scope_proposal=None
            return dict(args,necessary_scope=json.dumps(proposal,ensure_ascii=False))
        self.calls.append(name)
        args=scope_arguments(name,args)
        calls=[ToolCall('native_call_'+str(self.step),name,args)]
        if self.batch_actions and not loading:
            # An authored SDK response may carry several normal calls. The
            # actual loop still admits every call and commits writes serially.
            while (self.actions and self.actions[0][0] in offered
                    and (self.actions[0][0] in self.coalesce_tools) == (name in self.coalesce_tools)
                    and not (self.bind_new_business and not self.business_started
                        and self.actions[0][0] not in {'load_data','reload_data','load_sql','list_data','ask_user_question'})):
                next_name,next_args=self.actions.pop(0)
                next_args=scope_arguments(next_name,next_args)
                self.calls.append(next_name)
                calls.append(ToolCall('native_call_'+str(self.step)+'_'+str(len(calls)),next_name,next_args))
        return Response(tool_calls=calls)
    def stream_chat_structured(self,*args,**kwargs):
        from data_agent.llm.client import StreamTextDelta,StreamComplete
        response=self.chat(*args,**kwargs)
        if response.text:yield StreamTextDelta(response.text)
        yield StreamComplete(response)


class NativeRewriteModel(_NativeProductModel):
    """Select an exact offered baseline through the public terminal contract."""
    def __init__(self, audience='plain'):
        super().__init__('', None, None, None, [], expected_root_kind='presentation',authorization_permissions='none')
        self.audience = audience

    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        import json
        from tests.support.execution_authorization import authorization_response, is_authorization_request
        if is_authorization_request(tools):
            doc = json.loads(messages[-1]['content'])
            answers = {row['answer_ref']['answer_id'] for key in ('prior_business','prior_requests')
                       for row in doc.get(key, ()) if 'answer_ref' in row}
            selected, = answers
            return authorization_response(doc, permitted=self.authorization_permissions, history_answer_id=selected)
        if is_publication_review(system):
            return super().chat(messages, system, tools, **kwargs)
        from data_agent.llm.client import Response, ToolCall
        view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
        if view.get('rewrite_material'):
            return Response(tool_calls=[ToolCall('native_rewrite_submit', 'submit_answer', {'content': []})])
        assert len(view['reusable_answers']) == 1, 'Fixture requires exactly its original baseline.'
        return Response(tool_calls=[ToolCall('native_rewrite', 'rewrite_answer', {
            'source_answer': next(iter(view['answer_slots'])),
            'audience': self.audience, 'scope': 'turn'})])



def audit_reasons(answer):
    """Internal diagnostics stay inspectable without becoming public statements."""
    return "\n".join(str(item.get("reason", "")) for key in ("requirement_outcomes", "render_trace", "issues") for item in answer.get(key, []))


def audit_execution_errors(messages):
    """Original execution diagnostics, retained outside the public body."""
    return "\n".join(str(error) for message in messages
        for error in message.get("execution_error", {}).get("messages", []))


def published_refs(answer, kind, requirement_id=None):
    """Only the original renderer's retained objects, never mandatory targets."""
    return [part['ref'] for part in answer['render_trace']
        if part['kind']==kind and part['disposition']=='accepted'
        and (requirement_id is None or requirement_id in part['requirement_ids'])]


def assert_native_failure(loop,events,tool,answer):
    """Original failed operation closes once; private error is never delivery."""
    ends=[value for kind,value in events if kind=='turn_end']
    assert len(ends)==1 and ends[0]['status']=='failed' and answer is None,events
    assert not any(r['tool_name']==tool for r in loop.context.analysis_state.tool_receipts)
    output=next(value['web'] for kind,value in events if kind=='tool_result' and value['name']==tool)
    assert output['status']=='failed' and 'error' not in output and 'data' not in output
    private=[error for message in loop.messages for error in message.get('execution_error',{}).get('messages',[])]
    assert private and all(error not in ends[0]['execution_notice'] for error in private)


def assert_native_call_refusal(loop,events,tool,answer,*,code,arguments,original_request):
    """Exact invalid-argument refusal may persist a gap, never a tool product.

    This observer is deliberately separate from assert_native_failure: it
    cannot accept execution/permission/storage failures or arbitrary errors.
    """
    calls=[value for kind,value in events if kind=='tool_call' and value['name']==tool]
    assert len(calls)==1 and calls[0]['arguments']==arguments,events
    call_id=calls[0]['tool_call_id']
    messages=[m for m in loop.messages if m.get('role')=='tool'
        and m.get('tool_call_id')==call_id and m.get('name')==tool]
    assert len(messages)==1
    issue=messages[0]['tool_issue']
    assert {k:issue[k] for k in ('code','phase','fault_scope','recoverability')}=={
        'code':code,'phase':'admission','fault_scope':'call','recoverability':'correct_proposal'}
    assert issue['tool_name']==tool and issue['path']==[]
    public_issues=[value for kind,value in events if kind=='tool_issue' and value['name']==tool]
    assert len(public_issues)==1 and public_issues[0]['tool_call_id']==call_id
    assert public_issues[0]['code']==code
    results=[value for kind,value in events if kind=='tool_result' and value['name']==tool]
    assert len(results)==1 and results[0]['tool_call_id']==call_id
    output=results[0]['web']
    assert output['status']=='failed' and 'error' not in output and 'data' not in output
    assert 'artifacts' not in output
    assert not any(kind=='error' for kind,_ in events),events
    assert not any(m.get('execution_error') for m in loop.messages)
    assert not any(r['tool_name']==tool for r in loop.context.analysis_state.tool_receipts)
    roots=[r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')
        and r.get('original_text')==original_request and r.get('lifecycle_status')=='active']
    assert len(roots)==1 and issue['requirement_ids']==[roots[0]['id']]
    ends=[value for kind,value in events if kind=='turn_end']
    assert len(ends)==1 and ends[0]['status']=='completed' and isinstance(answer,dict),events
    assert answer['session_id']==loop.session_id==ends[0]['session_id']
    # HTTP owns its public run id; AcceptedAnswer retains AgentLoop's turn id.
    # Bind both actual owners through the same canonical reply and answer ref.
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.session.history import load_session
    starts=[value for kind,value in events if kind=='turn_start']
    assert len(starts)==1 and starts[0]['turn_id']==ends[0]['turn_id']
    assert ends[0]['run_state']['turn_id']==ends[0]['turn_id']
    assert answer['turn_id']==loop._publication_turn_id
    assert answer['body']==ends[0]['reply_content']
    with use_agent_context(loop.context):
        saved=load_session(loop.session_id)
        replies=[message for message in saved['messages'] if message.get('reply_id')==ends[0]['reply_id'] and message.get('answer_ref')]
        assert len(replies)==1 and replies[0]['content']==answer['body']
        assert replies[0]['answer_ref']['answer_id']==answer['answer_id']
        assert read_answer(loop.session_id,replies[0]['answer_ref'])==answer
    assert answer['audit_status']=='reviewed' and not answer['artifact_refs']
    snapshot=answer['source_snapshot']
    assert all(not snapshot[k] for k in ('claims','artifacts','effects'))
    original=[r for r in snapshot['requirements'] if r.get('request_root')]
    assert len(original)==1 and original[0]['id']==roots[0]['id']
    assert original[0]['source_request']==original[0]['text']==original_request
    outcomes=answer['requirement_outcomes']
    assert len(outcomes)==1 and outcomes[0]['requirement_id']==roots[0]['id']
    assert outcomes[0]['status'] in {'failed','not_computed'}
    kept=[part for part in answer['render_trace'] if part['disposition']=='accepted']
    assert kept and all(part['kind']=='gap' and part['requirement_ids']==[roots[0]['id']]
        and answer['body'][part['start']:part['end']]==part['rendered_text'] for part in kept)


def public_product_slots(view, filters=None):
    """Author a fixed model's display using public metadata, separately from goals."""
    if filters is None:return list(view.get('product_slots',{}))
    allowed={'kind','tool','dataset','statistic','metric','quantity','parameters','product_kind','action'}
    if any(set(wanted)-allowed for wanted in filters):raise ValueError('Unknown public product filter field')
    effects={e['id']:e for e in view.get('effects',[])+view.get('reusable_effects',[])}
    selected=[]
    for slot,p in view.get('product_slots',{}).items():
        target=p.get('target',{})
        fields={'kind':p['kind'],'tool':target.get('tool'),'dataset':target.get('dataset'),
            'statistic':target.get('statistic'),'metric':target.get('metric'),
            'parameters':target.get('business_product',{}).get('parameters',{}),
            'quantity':target.get('business_product',{}).get('quantity'),
            'product_kind':target.get('business_product',{}).get('kind'),
            'action':effects.get(p['ref'],{}).get('action')}
        if any(all((isinstance(v,dict) and all(fields[k].get(key)==value for key,value in v.items()))
                if k=='parameters' else fields[k]==v for k,v in wanted.items()) for wanted in filters):selected.append(slot)
    return selected


def fault_native_operation_binding(monkeypatch, session_id, action, fault, replacement=None):
    """Inject loss/drift at the original guard after native SDK admission."""
    from data_agent.agent.publication import turns
    original=turns.admit_native_call;fired=[]
    def admit(loop,frame,call,tool,arguments,*,on_input_preparation=None):
        result=original(loop,frame,call,tool,arguments,on_input_preparation=on_input_preparation)
        if loop.session_id==session_id and call.name==action and not fired:
            fired.append({'fault':fault,'admitted_arguments':deepcopy(arguments)})
            if fault=='missing_binding':loop._native_admission_state=None
            elif fault=='argument_drift':arguments.clear();arguments.update(deepcopy(replacement))
            else:raise AssertionError(fault)
        return result
    monkeypatch.setattr(turns,'admit_native_call',admit)
    return fired


def app_with_manager(manager):
    """Build the real Flask app with the test's existing AgentManager."""
    from data_agent.web.app import create_app

    app = create_app()
    app.config["agent_manager"] = manager
    return app


def upload_csv(http, data, filename):
    """Post the original CSV bytes through the real multipart upload route."""
    import io

    return http.post(
        "/api/upload",
        data={"file": (io.BytesIO(data), filename)},
        content_type="multipart/form-data",
    ).get_json()


def read_sse_events(response):
    """Read event names and JSON payloads from the Flask response in order."""
    import json

    return [
        (block.split('\n', 1)[0][7:], json.loads(block.split('\ndata: ', 1)[1]))
        for block in response.get_data(as_text=True).split('\n\n')
        if block.startswith('event:')
    ]


def native_http_turn(model, session_id, content):
    """One fixed-model turn through the real upload-free Flask/SSE endpoint."""
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.config import get_config
    import json
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config['agent_manager']=manager
    with app.test_client() as http:
        raw=http.post('/api/chat',json={'session_id':session_id,'message':content}).get_data(as_text=True)
        events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in raw.split('\n\n') if b.startswith('event:')]
        refreshed=http.get('/api/sessions/'+session_id).get_json()
    loop=manager.get(session_id)
    durable=json.loads((get_config().sessions_resolved/session_id/'run_state.json').read_text('utf-8'))
    ends=[d for kind,d in events if kind=='turn_end']
    assert len(ends)==1 and durable['turn_id']==ends[0]['turn_id'] and durable['status']==ends[0]['status']
    return {'app':app,'loop':loop,'events':events,'end':ends[0],'refreshed':refreshed,
        'saved':load_session(session_id),'answer':getattr(loop,'_accepted_answer',None),'durable':durable}


def audit_execution_codes(messages, tool):
    """Inspect actual scoped tool issues without parsing private error prose."""
    return [m['tool_issue']['code'] for m in messages
        if m.get('tool_issue',{}).get('tool_name')==tool]


def prepare_original_request(loop,content):
    """Exercise real host preparation with a canonical original user message.

    No semantic decision, method plan or provider response is manufactured.
    """
    loop._reset_turn_tracking()
    request_id='original_entry_'+str(len(loop.messages))
    loop.messages.append({'role':'user','content':content,'request_id':request_id})
    loop._prepare_analysis_turn(content)
    return next(r for r in loop.context.analysis_state.answer_requirements
        if r.get('request_root') and r.get('source_message_ref')==request_id)


def record_execution_targets(state, history, workspace, payload):
    """Construct an original pre-root catalogue-binding fixture."""
    from data_agent.agent.publication.deliveries import catalogue, matches
    from data_agent.agent.publication.runtime import collect_products
    from data_agent.agent.publication.contracts import ContractError, fields, text
    from data_agent.agent.publication.requirements import _source
    fields(payload,{"requirement_revision","bindings"})
    if type(payload["requirement_revision"]) is not int or payload["requirement_revision"]!=state.requirement_revision:
        raise ContractError("requirement_revision","需求版本已变化。")
    rows=payload["bindings"]
    if not isinstance(rows,list) or not 1<=len(rows)<=128:
        raise ContractError("delivery_bindings","绑定数量无效。")
    claims,artifacts,_,_,effects=collect_products(state,state.session_id)
    products={r["id"]:r for r in catalogue(claims,artifacts,effects)}
    staged=deepcopy(state.answer_requirements); seen=set()
    for index, row in enumerate(rows):
        fields(row,{"delivery_id","catalogue_ids"})
        did=text(row["delivery_id"],limit=128)
        owners=[(req,d) for req in staged if req.get("lifecycle_status")=="active" and not req.get('request_root')
                for d in req.get("necessary_deliveries",[]) if d["id"]==did]
        if len(owners)!=1 or did in seen: raise ContractError("delivery_identity","交付未知、重复或已撤回。",path=['bindings',index,'delivery_id'],fault_scope='call',recoverability='correct_proposal')
        req,delivery=owners[0];seen.add(did)
        original=_source(history,req["source_message_ref"])
        if original[req["source_start"]:req["source_end"]]!=req["original_text"]:
            raise ContractError("requirement_origin","原需求来源已变化。")
        ids=row["catalogue_ids"]
        if not isinstance(ids,list) or not 1<=len(ids)<=128 or len(set(encode(i) for i in ids))!=len(ids):
            raise ContractError("catalogue_ids","引用必须是唯一的有界宿主目录ID。",path=['bindings',index,'catalogue_ids'],fault_scope='call',recoverability='correct_proposal')
        expected=req.get("source_data_identities",{})
        if any(not workspace._receipt_identity_matches(n,i) for n,i in expected.items()):
            raise ContractError("requirement_version","原业务来源版本已变化。")
        if any(not isinstance(i,str) or i not in products or products[i].get("source_message_ref") not in {None,req["source_message_ref"]} or not matches(delivery,products[i],expected,explicit=True) for i in ids):
            raise ContractError("delivery_mismatch","目录产品不符合原交付的来源、指标、窗口或类型。",path=['bindings',index,'catalogue_ids'],fault_scope='call',recoverability='correct_proposal')
        req.setdefault("catalogue_bindings",{})[did]=list(ids)
    before=deepcopy(vars(state))
    try:
        if staged!=state.answer_requirements:
            import json
            from data_agent.utils.atomic_files import rollback_atomic_writes
            with rollback_atomic_writes():
                state.answer_requirements=staged
                state.requirement_revision+=1
                path=state.save()
                if json.loads(path.read_text(encoding="utf-8"))!=state.to_dict():
                    raise ContractError("target_persistence", "目标绑定持久化读回不一致。")
    except BaseException:
        vars(state).clear()
        vars(state).update(before)
        raise
    return {"requirement_revision":state.requirement_revision,"bound_delivery_ids":sorted(seen),"status":"host_verified_bindings"}


def update_requirements(state, snapshot, source_message_ref, changes, *, expected_revision):
    from data_agent.agent.publication.contracts import ContractError, fields, text, digest
    from data_agent.agent.publication.requirements import KINDS, ORIGIN, _source
    import hashlib

    if type(expected_revision) is not int or expected_revision != state.requirement_revision:
        raise ContractError("requirement_revision", "需求 revision 已变化。")
    content = _source(snapshot, source_message_ref)
    if not isinstance(changes, list) or len(changes) > 128:
        raise ContractError("requirement_changes", "需求变更必须为有界列表。")
    staged = deepcopy(state.answer_requirements)
    if any(not isinstance(r, dict) or r.get("origin") != ORIGIN for r in staged):
        raise ContractError("legacy_requirements", "旧需求协议不能继续运行，请新建会话。")
    original = encode(staged)
    ids, touched = [], set()
    for proposal in changes:
        fields(proposal, {"op", "start", "end", "kind"}, {"target_id","business_scope","source_answer_id","presentation_style","presentation_role","presentation_scope","purposes","change_axis"})
        op, start, end, kind = (proposal[k] for k in ("op", "start", "end", "kind"))
        if op == "replace":
            axis = proposal.get("change_axis")
            if axis not in {"goal", "source", "presentation"} or (kind == "presentation") != (axis == "presentation"):
                raise ContractError("requirement_change_axis", "替换必须明确目标、来源或表达轴，且与目标类型相容。")
        elif "change_axis" in proposal:
            raise ContractError("requirement_change_axis", "只有replace可以声明change_axis。")
        if (not isinstance(op,str) or op not in {"add", "replace", "withdraw", "reuse"}
                or not isinstance(kind,str) or kind not in KINDS
                or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(content)):
            raise ContractError("requirement_change", "需求操作、类型或原文范围无效。")
        if "source_answer_id" in proposal: text(proposal["source_answer_id"],limit=128)
        scope_issue=None
        if "business_scope" in proposal:
            from data_agent.agent.publication.deliveries import validate_business_scope
            try: validate_business_scope(proposal["business_scope"])
            except (ContractError,TypeError) as exc:
                if op!="add" or any(p.get("op","add")!="add" for p in changes):
                    raise ContractError("unresolved_business_scope", str(exc)) from exc
                scope_issue={"code":"unresolved_business_scope","field":"business_scope","reason":str(exc),"proposal":deepcopy(proposal["business_scope"]),"proposal_sha256":digest(encode(proposal["business_scope"]))}
        if "presentation_style" in proposal and proposal["presentation_style"] not in {"business","analyst","manager","plain","technical"}:
            raise ContractError("requirement_style", "表达偏好无效。")
        if "presentation_role" in proposal and (kind!="presentation" or proposal["presentation_role"] not in {"style","delivery","explanation","constraint"}):
            raise ContractError("requirement_role", "表达需求职责无效。")
        if proposal.get("presentation_role") == "constraint" and any(k in proposal for k in (
                "business_scope", "purposes", "source_answer_id", "presentation_style", "presentation_scope")):
            raise ContractError("constraint_binding", "全篇约束不能引入事实、开放片段或原答案交付绑定。")
        if "presentation_scope" in proposal and (
                kind != "presentation" or proposal.get("presentation_role") != "style"
                or not proposal.get("presentation_style")
                or not isinstance(proposal["presentation_scope"], str)
                or proposal["presentation_scope"] not in {"turn", "session"}):
            raise ContractError("requirement_presentation_scope", "表达偏好生效范围无效。")
        if "purposes" in proposal:
            purposes=proposal["purposes"]
            if not isinstance(purposes,list) or not 1<=len(purposes)<=4 or any(not isinstance(v,str) or v not in {"knowledge","interpretation","limitation","conditional_action"} for v in purposes) or len(set(purposes))!=len(purposes):
                raise ContractError("requirement_purposes", "交付用途无效。")
        span = text(content[start:end])
        source = {"source_message_ref":source_message_ref,"source_start":start,"source_end":end}
        temporary_override = False
        if op != "add":
            target = proposal.get("target_id")
            found = [r for r in staged if r["id"] == target and r["lifecycle_status"] == "active"]
            if len(found) != 1 or target in touched:
                raise ContractError("requirement_target", "需求目标未知、已撤回或在同批重复修改。")
            touched.add(target)
            if op == "replace" and kind != found[0]["semantic_kind"]:
                raise ContractError("requirement_change_axis", "表达替换不能撤回业务目标；替换须保持目标类型。")
            if op == "reuse":
                if kind != found[0]["semantic_kind"] or set(proposal) - {"op", "start", "end", "kind", "target_id"}:
                    raise ContractError("requirement_reuse", "等价复用必须引用同类原目标，不能改变执行范围或身份。")
                reference = dict(source, original_text=span, source_history_revision=snapshot.revision, source_history_digest=snapshot.sha256)
                references = found[0].setdefault("continuation_refs", [])
                if reference not in references:
                    references.append(reference)
                ids.append(target)
                continue
            temporary_override = (op == "replace" and kind == "presentation"
                and proposal.get("presentation_role") == "style" and proposal.get("presentation_style")
                and proposal.get("presentation_scope", "turn") == "turn"
                and found[0].get("presentation_role") == "style"
                and found[0].get("presentation_scope", "session") == "session")
            if not temporary_override:
                found[0].update(lifecycle_status="withdrawn",retired_by=source)
        elif "target_id" in proposal:
            raise ContractError("requirement_target", "新增需求不能携带替换目标。")
        if op == "withdraw":
            continue
        rid = "rq_" + hashlib.sha256(encode([state.session_id,source_message_ref,start,end,kind]).encode()).hexdigest()[:20]
        existing = [r for r in staged if r["id"] == rid]
        if existing:
            if existing[0]["lifecycle_status"] != "active":
                raise ContractError("requirement_revival", "旧输入不能复活已撤回需求。")
        else:
            staged.append(dict(id=rid,original_text=span,semantic_kind=kind,lifecycle_status="active",origin=ORIGIN,
                               business_scope={},source_history_revision=snapshot.revision,source_history_digest=snapshot.sha256,**source))
        if "business_scope" in proposal:
            req=next(r for r in staged if r["id"]==rid)
            if scope_issue: req["scope_issue"]=scope_issue
            else: req["business_scope"]=deepcopy(proposal["business_scope"])
        if "source_answer_id" in proposal: next(r for r in staged if r["id"]==rid)["source_answer_id"]=proposal["source_answer_id"]
        req=next(r for r in staged if r["id"]==rid)
        if op=="replace" and proposal["change_axis"]=="source" and not temporary_override:
            req["source_binding"]={"status":"pending","replaces_requirement_id":target}
        for key in ("presentation_style","presentation_role","presentation_scope","purposes"):
            if key in proposal: req[key]=deepcopy(proposal[key])
        if req.get("presentation_role")=="style" and req.get("presentation_style"):
            # New unspecified preferences belong only to their source request.
            # Missing scope in historical records retains its original semantics.
            req.setdefault("presentation_scope", "turn")
            for prior in staged:
                same_scope = (prior.get("presentation_scope", "session") == req["presentation_scope"]
                    and (req["presentation_scope"] == "session" or prior.get("source_message_ref") == source_message_ref))
                if prior["id"]!=rid and prior.get("presentation_role")=="style" and prior.get("presentation_style") and prior["lifecycle_status"]=="active" and same_scope:
                    prior.update(lifecycle_status="withdrawn",retired_by=source)

        ids.append(rid)
    # History retains retired obligations; the current snapshot and each
    # change batch have their own bounds. History length is not a turn budget.
    if encode(staged) != original:
        state.answer_requirements = staged
        state.requirement_revision += 1
    return ids


def publish(loop, raw):
    """Run host composition for an explicitly constructed offline draft."""
    from dataclasses import replace
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import ContractError, PreparedDraft

    snapshot = raw.snapshot if isinstance(raw, PreparedDraft) else None
    snapshot = snapshot or snapshot_for_turn(loop)
    if isinstance(raw, PreparedDraft):
        draft = replace(raw, snapshot=snapshot)
    else:
        try:
            parse_draft(raw, snapshot.digest)
        except ContractError as exc:
            runtime._archive_candidate(loop, snapshot, raw, [{'code': exc.code, 'reason': str(exc)}])
            raise ContractError('request_terminal_draft', '宿主终稿合同错误：'+exc.code, path=exc.path) from exc
        draft = PreparedDraft(raw, snapshot.digest, snapshot=snapshot)
    service = runtime._publication_service_for(loop, draft)
    if not isinstance(raw, PreparedDraft):
        answer = _compose_sections(service, raw)
    elif draft.product_admissions is None:
        answer = _compose_fixture(service, draft.as_dict(), digest(draft.encoded))
    else:
        answer = service.publish(draft)
    return runtime._record_candidate(loop, draft, answer)


def commit(loop, assistant_msg, final_text):
    """Exercise the same commit fences on an explicitly constructed fixture."""
    from unittest.mock import patch
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import current_request_root

    if current_request_root(loop.context.analysis_state, loop.messages):
        return runtime._commit(loop, assistant_msg, final_text)
    def refresh_fixture(owner, **kwargs):
        kwargs.pop('issued_receipts', None)
        return snapshot_for_turn(owner, **kwargs)
    with patch.object(runtime, 'snapshot_for_turn', refresh_fixture):
        return runtime._commit(loop, assistant_msg, final_text)


def model_publication_context(snapshot, state, *, budget=None, measure=None, soft_budget=None):
    """Legacy fixture view with the original projection-only capacity oracle."""
    from data_agent.agent.publication.runtime import model_publication_context as render
    from data_agent.agent.publication.continuation_view import deferred_completed_refs
    from data_agent.agent.publication.deliveries import matches, project_deliveries
    from data_agent.config import get_config
    from data_agent.llm.request_policy import count_request_tokens

    host = snapshot.as_dict()
    host_ids = {r['id'] for r in host['requirements']}
    original = [r for r in state.answer_requirements
                if r['id'] in host_ids and r.get('lifecycle_status') == 'active' and not r.get('request_root')]
    rows, projection = _project_pre_root(project_deliveries, original, host['claims'], host['artifacts'],
        effects=host.get('effects', []))
    reusable, visible = [], set()
    for row in rows:
        ids = [d['id'] for req in original for d in req.get('necessary_deliveries', [])
               if matches(d, row, req.get('source_data_identities', {}), explicit=True)
               and row.get('source_message_ref') in {None, req['source_message_ref']}]
        if ids:
            reusable.append({'id': row['id'], 'delivery_ids': ids})
            visible.update(row['claim_ids'])
    context = render(snapshot, state, request_id=None, rows=rows, projection=projection,
                     completed_detail=deferred_completed_refs(host, state, None, []), extra_visible_claims=visible)
    context["reusable_products"] = reusable
    if budget is None and soft_budget is None:
        return context
    cfg = get_config()
    if soft_budget is not None or measure is None:
        view_tokens = count_request_tokens(cfg.model_id, [{"role":"system","content":encode(context)}],
                                           tokenizer_path=cfg.model_tokenizer)["tokens"]
    if soft_budget is not None:
        context["model_view_budget"] = {"soft_target_tokens":soft_budget, "expanded_past_soft_target":view_tokens > soft_budget}
    if budget is None or (measure(context) if measure is not None else view_tokens) <= budget:
        return context
    return {"snapshot_digest":snapshot.digest,"model_view_schema":"publication_model_view.v1",
            "model_view_issue":{"code":"publication_context_size","reason":"必要交付及上下文超过当前模型完整请求的token容量预算；宿主保留全部已核事实，开放解释本轮未核，需分批完成。"},
            "requirements":[{"id":r["id"],"source_turn":r["source_turn"],"withdrawn":r["withdrawn"]} for r in host["requirements"]],
            "claims":[],"artifacts":[],"model_view_instruction":"必要目录超预算；仅用实际submit_answer通道提交content=[]，宿主保留事实及容量缺口。不得补值、生成未核解释或宣称全部完成。"}


def publication_prompt(loop, *, base_prompt=""):
    """Inspect a fixture view through the same model transport projection."""
    from data_agent.agent.publication.runtime import _publication_prompt

    snapshot, baselines = snapshot_for_turn(loop, with_baselines=True, offer_rewrites=True)
    return _publication_prompt(loop, snapshot, baselines, base_prompt)


def _context_claim_ids(requirement, claims, owned):
    from data_agent.agent.publication.requirements import target_datasets
    scope=set(target_datasets(requirement)); allowed=[]
    for claim in claims:
        if claim["id"] in owned:
            allowed.append(claim["id"]);continue
        if requirement.get('request_root'): continue
        sources={n for p in claim["basis_refs"] for n in p["data_identities"]}
        if not sources or not sources.issubset(scope): continue
        parameters=claim.get("target",{}).get("parameters",{})
        if all(parameters.get(k)==v for k,v in requirement.get("business_scope",{}).get("parameters",{}).items()):
            allowed.append(claim["id"])
    return allowed


def bind_pre_root_requirements(state, claims, artifacts=(), *, effects=(), source_answers=None,
                               product_gaps=(), catalogue_projection=None, request_id=None,
                               allow_original_duties=True):
    """Evaluate the pre-root shapes used by the original component fixtures."""
    from data_agent.agent.publication.contracts import rendered_product_refs
    from data_agent.agent.publication.deliveries import OPEN_KINDS, project_deliveries
    from data_agent.agent.publication.requirements import bind_requirements, target_datasets
    if catalogue_projection is None:
        catalogue_projection = project_deliveries(state.answer_requirements, claims, artifacts,
            effects=effects, product_gaps=product_gaps, state=state)
    _, projection = catalogue_projection
    source_answers = source_answers or {}
    rendered = {aid: rendered_product_refs(answer) for aid, answer in source_answers.items()}
    bindings = bind_requirements(state, claims, artifacts, effects=effects, source_answers=source_answers,
        product_gaps=product_gaps, catalogue_projection=catalogue_projection, request_id=request_id,
        allow_original_duties=allow_original_duties)
    for req in state.answer_requirements:
        if (req.get('lifecycle_status') != 'active' or req.get('request_root')
                or req.get('presentation_role') == 'constraint'):
            continue
        binding = {}
        bindings[req['id']] = binding
        pending = req.get("source_binding", {})
        if pending.get('stale_source_dependencies'):
            binding['gap']={'status':'evidence_insufficient','reason':'当前分析已换源；旧派生对象仍依赖原版本，须在新来源上重建并显式绑定，历史结果不代替当前义务。'}
            continue
        load_failures = [v for name, v in pending.get("load_failures", {}).items() if name in target_datasets(req)]
        if load_failures:
            binding["gap"] = {"status": "failed", "reason": "；".join(dict.fromkeys(v["reason"] for v in load_failures))}
            continue
        if pending.get("status") == "pending" and any(not pending.get("verified_load_receipts", {}).get(n) for n in pending.get("required_load_datasets", [])):
            binding["gap"] = {"status": "evidence_insufficient", "reason": "新版来源尚未成功加载核验；旧版数据与已接受答案保留，不能代替新版目标。"}
            continue
        if req.get("source_answer_id"):
            published = rendered.get(req['source_answer_id'])
            if published is None:
                binding["gap"]={"status":"evidence_insufficient","reason":"指定原接受答案无法核实，不能猜测最新结果。"};continue
            prior_ids, prior_artifacts, prior_effects = published.values()
            binding["claim_ids"]=[c["id"] for c in claims if c["id"] in prior_ids]
            binding['artifact_ids'] = [a['id'] for a in artifacts if a['id'] in prior_artifacts]
            if prior_artifacts - set(binding['artifact_ids']):
                binding['gap'] = {'status': 'evidence_insufficient', 'reason': '原答案的精确产物已不可用，不能以其他图表代替。'}
            binding["effect_ids"]=[e["id"] for e in effects if e["id"] in prior_effects]
            effect_gaps=[e["completion_gap"] for e in effects if e["id"] in prior_effects and e.get("completion_gap")]
            if effect_gaps:binding["gap"]={"status":"evidence_insufficient","reason":"；".join(dict.fromkeys(g["reason"] for g in effect_gaps))}
            if prior_effects-set(binding["effect_ids"]):binding["gap"]={"status":"evidence_insufficient","reason":"原答案的操作对象或效果已变化，不能复用旧完成凭据。"}
            if prior_ids and not binding["claim_ids"]:
                binding["gap"]={"status":"evidence_insufficient","reason":"原答案没有同版本当前可核结果。"}
        deliveries=req.get("necessary_deliveries",[])
        owned=[];produced=[];operated=[];missing=[]
        for delivery in deliveries:
            if delivery["kind"] in OPEN_KINDS: continue
            result=projection[delivery["id"]]
            owned.extend(result["claim_ids"]);produced.extend(result["artifact_ids"]);operated.extend(result["effect_ids"])
            if result["gap"]: missing.append(result["gap"])
        if owned: binding["claim_ids"]=list(dict.fromkeys(owned))
        if produced: binding["artifact_ids"]=list(dict.fromkeys(produced))
        if operated: binding["effect_ids"]=list(dict.fromkeys(operated))
        if missing: binding["gap"]={"status":"failed" if any(g["status"]=="failed" for g in missing) else "evidence_insufficient" if any(g["status"]=="evidence_insufficient" for g in missing) else "not_computed","reason":"；".join(dict.fromkeys(g["reason"] for g in missing))}
        if req["semantic_kind"]=="result" and not deliveries:
            binding["gap"]={"status":"not_computed","reason":"原业务目标尚未在执行前声明必要交付；成功工具调用不自动代表目标完成。"}
        purposes=list(req.get("purposes",[]))
        purposes.extend(d["kind"] for d in deliveries if d["kind"] in OPEN_KINDS)
        if not purposes and req["semantic_kind"] in {"knowledge","presentation","conditional_action"}:
            purposes=[{"knowledge":"knowledge","presentation":"interpretation","conditional_action":"conditional_action"}[req["semantic_kind"]]]
        if purposes: binding["open_purposes"]=list(dict.fromkeys(purposes))
        contextual=_context_claim_ids(req,claims,binding.get("claim_ids",[]))
        if contextual: binding["context_claim_ids"]=contextual
        if req.get('presentation_role')=='style':
            # Style describes the whole answer. Explicit extra content belongs
            # to its original separate goal, never four synthetic deliveries.
            binding['open_purposes']=[]
            binding['claim_ids']=[]
            binding['artifact_ids']=[]
            binding['effect_ids']=[]
    # Presentation context follows explicit accepted reuse, not whichever
    # answer/receipt happens to be newest. Rebuild from current verified source
    # bindings and the same exact execution proofs; no old prose is inherited.
    requirements={r['id']:r for r in state.answer_requirements}
    by_id={c['id']:c for c in claims}
    for req in state.answer_requirements:
        sources=req.get('context_sources')
        if not sources or req.get('lifecycle_status')!='active': continue
        binding=bindings[req['id']]
        inherited=[]; has_context=False; matched_sources=set()
        for relation in sources:
            source=requirements.get(relation['requirement_id'])
            if (not source or source.get('lifecycle_status')!='active'
                    or not (source.get('semantic_kind')=='result' or source.get('request_root'))
                    or any(source.get(k,{})!=relation.get(k,{}) for k in ('source_message_ref','business_scope','source_data_identities'))):
                continue
            origin=bindings.get(source['id'],{})
            if origin.get('gap') and req.get('source_answer_id') not in source_answers:continue
            matched_sources.add(source['id'])
            has_context = has_context or bool(origin.get('context_claim_ids') or origin.get('claim_ids')
                or origin.get('artifact_ids') or origin.get('effect_ids')
                or origin.get('product_artifact_ids') or origin.get('product_effect_ids'))
            inherited.extend(cid for cid in origin.get('context_claim_ids', origin.get('claim_ids', []))
                             if cid in by_id and by_id[cid]['basis_refs'])
        if req.get('source_answer_id'):
            # Exact accepted reuse carries only products actually published by
            # that selected answer. Current business receipts may include later
            # or unselected facts; they are not a new answer context authority.
            selected_answer = source_answers.get(req['source_answer_id'])
            published = rendered.get(req['source_answer_id'], {})
            claim_refs = published.get('claim', set())
            inherited = [cid for cid in inherited if cid in claim_refs]
            # An exact selected accepted body is also presentation context when
            # it published no products. Existing source/fresh qualification and
            # the once review still apply; this grants no computational proof.
            source_ids={r['id'] for r in selected_answer['source_snapshot']['requirements']
                if not r['withdrawn']} if selected_answer else set()
            if (selected_answer and selected_answer.get('body') and matched_sources
                    and matched_sources=={s['requirement_id'] for s in sources}
                    and matched_sources.issubset(source_ids)
                    and not any(published.values())):
                has_context=True
        allowed=list(dict.fromkeys(inherited))
        binding['context_claim_ids']=allowed
        # A prior multi-goal answer cannot import unrelated mandatory facts.
        binding['claim_ids']=[cid for cid in binding.get('claim_ids',[]) if cid in allowed]
        if not (allowed or binding.get('artifact_ids') or binding.get('effect_ids') or has_context):
            binding['gap']={'status':'evidence_insufficient','reason':'明确复用的原目标尚无当前同来源、范围和执行身份的核验上下文。'}
    return bindings


def snapshot_for_turn(loop, *, _save=True, **kwargs):
    """Interpret the original pre-root section-author fixture offline."""
    from unittest.mock import patch
    from data_agent.agent.publication import deliveries, runtime
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.deliveries import matches
    from data_agent.agent.publication.turns import current_request_message, current_request_root
    from data_agent.session.history import load_canonical_history

    state = loop.context.analysis_state
    if current_request_root(state, loop.messages):
        return runtime.snapshot_for_turn(loop, _save=_save, **kwargs)
    if _save:
        loop._auto_save()
    history = load_canonical_history(loop.session_id)
    request = current_request_message(loop.session_id, history.messages)
    last_request = request.get('request_id')

    selected = [r for r in state.answer_requirements if r['id'] in loop.context.turn_requirement_ids
                or r.get('source_message_ref') == last_request
                or r.get('retired_by', {}).get('source_message_ref') == last_request
                or any(ref['source_message_ref'] == last_request for ref in r.get('continuation_refs', []))]
    legacy = [req for req in selected if req.get('lifecycle_status') == 'active'
                and not req.get('request_root') and req.get('necessary_deliveries')]
    collect_original, project, freeze = runtime.collect_products, deliveries.project_deliveries, HostSnapshot.freeze
    gaps = []

    def collect(*args, receipt_ids, hypothesis_refs=(), **options):
        hypotheses = [ref for ref in state.hypothesis_sets if not ref.get('business_requirement_id')]
        products = collect_original(*args, receipt_ids=None,
                                    hypothesis_refs=[*hypothesis_refs, *hypotheses], **options)
        for row in products[-2]:
            if any(matches(d, row, req.get('source_data_identities', {}), explicit=True)
                   and row.get('source_message_ref') in {None, req['source_message_ref']}
                   for req in legacy for d in req['necessary_deliveries']):
                receipt_ids.update(row['receipt_ids'])
        gaps[:] = [g for g in products[2] if g.get('receipt_id') in receipt_ids or g.get('hypothesis_id')]
        return products

    def freeze_legacy(**payload):
        plan = encode(state.analysis_plan or {})
        pending = _legacy_hypothesis_pending(loop, payload['current_use_requirements'], gaps, history)
        if pending and plan != encode(state.analysis_plan or {}):
            from data_agent.agent.publication.contracts import ContractError
            raise ContractError('hypothesis_pending_context', 'Original pending-role plan changed before snapshot freeze.')
        for req in payload['requirements']:
            req['verified_limits'].extend(item for item in pending.get(req['id'], ())
                                          if item not in req['verified_limits'])
        return freeze(**payload)

    def recorded_analysis_shape(loop):
        return any(r['id'] in loop.context.turn_requirement_ids and r.get('lifecycle_status') == 'active'
                   and r.get('semantic_kind') != 'knowledge' for r in state.answer_requirements)

    with patch.object(runtime, 'current_request_uses_data', recorded_analysis_shape), \
            patch.object(runtime, 'current_publication_requirement', lambda req: True), \
            patch.object(runtime, 'bind_requirements', bind_pre_root_requirements):
        if not legacy:
            return runtime._snapshot_for_request(loop, history, None, last_request, **kwargs)
        with patch.object(runtime, 'collect_products', collect), patch.object(HostSnapshot, 'freeze', freeze_legacy), \
                patch.object(deliveries, 'project_deliveries', lambda *args, **kw: _project_pre_root(project, *args, **kw)):
            return runtime._snapshot_for_request(loop, history, None, last_request, **kwargs)


def _project_pre_root(project, requirements, claims, artifacts, *, effects=(), rows=None, **kwargs):
    """Exercise saved fixture selections using only prequalified test rows."""
    from data_agent.agent.artifact_refs import trust_delivery_gap
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.deliveries import catalogue, matches

    chosen = [(req, need, req['catalogue_bindings'][need['id']]) for req in requirements
              if not req.get('request_root') and req.get('catalogue_bindings')
              for need in req['necessary_deliveries'] if need['id'] in req['catalogue_bindings']]
    if chosen:
        if rows is None:
            rows = catalogue(claims, artifacts, effects)
        qualified = {} if qualified is None else qualified
        context = get_current_context()
        for req, need, refs in chosen:
            eligible = {row['id'] for row in rows if row['id'] in refs
                        and row.get('source_message_ref') in {None, req['source_message_ref']}
                        and matches(need, row, req.get('source_data_identities', {}), explicit=True)}
            gap = trust_delivery_gap(context.analysis_state, need) if context else None
            qualified[need['id']] = (eligible, gap, set())
    return project(requirements, claims, artifacts, effects=effects, rows=rows, **kwargs)


def _legacy_hypothesis_pending(loop, requirements, gaps, history):
    """Reconstruct the original test document so its saved contents remain testable."""
    if not gaps:
        return {}
    from data_agent.agent.context import get_current_context
    state = loop.context.analysis_state
    context = get_current_context()
    if (context is None or context.session_id != loop.session_id
            or context.analysis_state is not state):
        return {}
    from data_agent.agent.publication.facts import MAX_RESULT_BYTES
    from data_agent.config import get_config
    from pathlib import Path
    selected = {row['id'] for row in requirements if row.get('request_root')
                and row.get('business_requirement_id') == row['id']}
    result = {}
    for gap in gaps:
        item, part = gap.get('public_context'), gap.get('semantic_part')
        if (gap.get('business_requirement_id') is not None
                or not isinstance(item,dict) or item.get('kind') != 'hypothesis_pending'
                or not isinstance(part,dict) or part.get('business_requirement_id')):
            continue
        try:
            refs = [ref for ref in state.hypothesis_sets
                    if ref.get('id') == part.get('hypothesis_set_id')]
            if len(refs) != 1:
                continue
            path = Path(refs[0]['artifact_path']).resolve()
            own = (get_config().sessions_resolved/loop.session_id).resolve()
            if not path.is_relative_to(own) or path.stat().st_size > MAX_RESULT_BYTES:
                continue
            candidate = json.loads(path.read_text(encoding='utf-8'))
            plan = state.analysis_plan or {}
            owners = {delivery['requirement_id'] for step in plan.get('method_plan', [])
                      for delivery in step.get('required_deliveries', [])
                      if delivery['kind'] == 'hypothesis' and candidate['dataset'] in delivery['scope']['datasets']
                      and delivery['requirement_id'] in selected}
            if (len(owners) != 1 or plan.get('id') != candidate['plan_id']
                    or part.get('candidate_plan_id') != candidate['plan_id']
                    or gap.get('plan_id') != candidate['plan_id']
                    or part.get('source_artifact',{}).get('sha256') != refs[0].get('sha256')
                    or item.get('dataset') != candidate['dataset']
                    or part.get('hypothesis_id') != item.get('hypothesis_id')
                    or not any(row['id'] == item['hypothesis_id'] for row in candidate['hypotheses'])):
                continue
            pending = result.setdefault(next(iter(owners)),[])
            if item not in pending:
                pending.append(deepcopy(item))
        except (ValueError,OSError,KeyError,TypeError):
            continue
    return result


def parse_draft(raw, snapshot_digest):
    from data_agent.agent.publication.contracts import ContractError, PURPOSES, SCHEMA, fields, refs, strict_loads, text, text_unit_spans

    draft = strict_loads(raw)
    fields(draft,{"schema","sections"})
    if draft["schema"] != SCHEMA:
        raise ContractError("unsupported_schema", "新会话只接受当前 answer_bindings 合同；历史协议仅供只读。")
    sections = draft["sections"]
    if not isinstance(sections,list) or len(sections)>64:
        raise ContractError("invalid_sections", "终局 section 超过上限或格式无效。")
    total = sum(len(s.get("parts", [])) for s in sections if isinstance(s, dict) and isinstance(s.get("parts"), list))
    if total > 256:
        raise ContractError("parts_size", "终局节点超过上限。")
    issues = []
    for si,section in enumerate(sections):
        try:
            fields(section,{"requirement_ids","parts"})
            if not refs(section["requirement_ids"]):
                raise ContractError("unbound_section", "终局 section 没有需求来源。")
            if not isinstance(section["parts"],list):
                raise ContractError("invalid_parts", "终局 parts 必须为列表。")
        except ContractError as exc:
            issues.append({"code":exc.code,"reason":str(exc),"part_id":f"s{si}"})
            sections[si] = {"requirement_ids":[],"parts":[]}
            continue
        for pi,part in enumerate(section["parts"]):
            try:
                if not isinstance(part,dict):
                    raise ContractError("invalid_part", "终局节点必须为对象。")
                kind = part.get("kind")
                if not isinstance(kind, str):
                    raise ContractError("invalid_kind", "未知终局节点类型。")
                if kind in {"claim","artifact","effect"}:
                    fields(part,{"kind","ref"})
                    text(part["ref"],limit=128)
                elif kind == "text":
                    fields(part,{"kind","purpose"},{"text","runs","claim_refs","text_units"})
                    if ('text' in part) == ('runs' in part):
                        raise ContractError('invalid_fields', '开放段须择一提交原文或有类型片段。')
                    if not isinstance(part["purpose"], str) or part["purpose"] not in PURPOSES:
                        raise ContractError("invalid_purpose", "未知开放片段用途。")
                    if 'text' in part:
                        text(part["text"])
                        if "text_units" in part:text_unit_spans(part["text"],part["text_units"])
                    part["claim_refs"] = refs(part.get("claim_refs",[]))
                else:
                    raise ContractError("invalid_kind", "未知终局节点类型。")
            except ContractError as exc:
                # Keep original positions. Model input cannot create this internal node.
                section["parts"][pi] = {"kind":"invalid","code":exc.code,"reason":str(exc)}
    draft["issues"] = issues
    return draft


def _compose_sections(service, raw):
    from data_agent.agent.publication.contracts import ContractError, digest
    from data_agent.agent.publication.answer_references import build_reference_catalog, compile_runs

    try:
        raw_digest = digest(raw if isinstance(raw, str) else "")
    except UnicodeEncodeError:
        raw_digest = digest(ascii(raw))
    try:
        draft = parse_draft(raw, service.snapshot.digest)
    except ContractError as exc:
        draft = {'sections': [], 'issues': [{'code': exc.code, 'reason': str(exc), 'part_id': None}]}
    host = service.snapshot.as_dict()
    claims = {row['id']: row for row in host['claims']}
    requirements = {row['id']: row for row in host['requirements']}
    for section in draft['sections']:
        for i, part in enumerate(section['parts']):
            if part.get('kind') != 'text' or 'runs' not in part:
                continue
            try:
                compiled = compile_runs(part.pop('runs'), build_reference_catalog(
                    [claims[ref] for ref in part.get('claim_refs', []) if ref in claims],
                    requirements=[requirements[rid] for rid in section['requirement_ids'] if rid in requirements],
                    rule_context=service.rule_context))
                part.update(text=compiled['text'], host_bindings=compiled['host_bindings'])
            except ContractError as exc:
                section['parts'][i] = {'kind': 'invalid', 'code': exc.code, 'reason': str(exc)}
    return _compose_fixture(service, draft, raw_digest)


def _compose_fixture(service, draft, raw_digest):
    from data_agent.agent.publication.deliveries import formal_product_owners, product_admissions
    from data_agent.agent.publication.runtime import _product_maps

    host = service.snapshot.as_dict()
    products = _product_maps(host['claims'], host['artifacts'], host['effects'])
    admissions = product_admissions(host['requirements'], products)

    requirements = {r['id']: r for r in host['requirements']}
    selected = {}
    for section in draft['sections']:
        rids = section['requirement_ids']
        if not requirements.keys() >= set(rids):
            continue
        for part in section['parts']:
            key = part['kind'], part.get('ref')
            for rid in rids:
                req = requirements[rid]
                if req['withdrawn']:
                    continue
                if 'declared' in admissions.get(key, {}).get(rid, ()) or (
                        key[0] == 'claim' and req.get('request_root') and key[1] in req.get('context_claim_ids', ())):
                    selected.setdefault(key, set()).add(rid)
    return service._compose(draft, raw_digest, admissions, formal_product_owners(admissions, selected=selected))


from data_agent.agent.publication.service import PublicationService as _CurrentPublicationService


class PublicationService(_CurrentPublicationService):
    """Send original section-author fixtures to the current compositor."""
    def publish(self, raw):
        from data_agent.agent.publication.contracts import PreparedDraft

        if isinstance(raw, PreparedDraft):
            if raw.snapshot_digest != self.snapshot.digest or raw.product_admissions is not None:
                return super().publish(raw)
            return _compose_fixture(self, raw.as_dict(), digest(raw.encoded))
        return _compose_sections(self, raw)


def seed_prior_delivery(requirements, answer, fresh_ids):
    """Historical read-only reconstruction of the former direct-product seed.

    New commit recovery uses the original retained composition below instead
    of turning a not-yet-committed object into an alleged prior delivery.
    """
    from data_agent.agent.publication.runtime import _published_product_refs

    published = _published_product_refs(answer)
    seeded = []
    for req in requirements:
        if (req.get('withdrawn') or req.get('inherited_answer') or req.get('gap')
                or not req.get('request_root')):
            seeded.append(req)
            continue
        carried = {kind: [ref for ref in published[kind] if ref in fresh_ids[kind]]
                   for kind in ('claim', 'artifact', 'effect')}
        direct = set(req.get('direct_product_refs', ()))
        if not direct or not direct <= set(carried['claim']):
            seeded.append(req)
            continue
        seeded.append(dict(req, prior_delivery={'answer_id': answer['answer_id'], 'products': carried}))
    return seeded


def candidate_products(requirements, available, *, admissions=None):
    from data_agent.agent.publication.deliveries import product_admissions

    if admissions is None:
        admissions = product_admissions(requirements, available)
    return {key for key, owners in admissions.items()
            if any('candidate' in roles for roles in owners.values())}


def public_inherited_answer(inherited):
    """Semantic view of host-verified inheritance, not reversible proof data.

    The full original reference, support spans/hashes and product manifest stay
    in HostSnapshot and the ReviewFrame-bound request. This view conveys which
    original duty was completed without asking a model to re-prove receipts.
    """
    reference = inherited['answer_ref']
    obligations = []
    for support in inherited['support']:
        for check in support.get('obligation_checks', []):
            row = {key: deepcopy(check[key]) for key in ('source','kind','outcome','reason') if key in check}
            if row not in obligations:
                obligations.append(row)
    return {'answer_id': reference['answer_id'], 'reply_id': inherited['reply_id'],
        'content_sha256': reference['content_sha256'], 'source_snapshot_digest': inherited['source_snapshot_digest'],
        'business_requirement_id': inherited['business_requirement_id'],
        'requirement_id': inherited['requirement_id'], 'source_turn': inherited['source_turn'],
        'outcome': deepcopy(inherited['outcome']), 'obligations': obligations}


def coverage_slots(request):
    """Fixed structural slots bound before dispatch, never guessed from a return."""
    requests=[p for p in request['parts'] if p.get('kind')=='request']
    return {('request' if len(requests)==1 else 'request_'+str(i)):p
        for i,p in enumerate(requests)}


def expand_answer_references(context):
    """Test decoder for the production reference-role compaction round trip."""
    from data_agent.agent.publication.answer_references import _fail
    roles, result = context.get('reference_roles', []), {}
    for slot, original in context.get('answer_references', {}).items():
        row = deepcopy(original)
        if 'role_ref' in row:
            index = row.pop('role_ref')
            if type(index) is not int or not 0 <= index < len(roles) or 'producer_role' in row:
                _fail('context', '方法描述索引不属于当前完整请求。')
            row['producer_role'] = deepcopy(roles[index])
        result[slot] = row
    return result


def resolve_reference(catalog, ref, kind=None):
    """Test resolver for explicit catalogue handles in bounded-expression witnesses."""
    from data_agent.agent.publication.answer_references import _lookup
    row = _lookup(catalog, ref)
    if kind is not None and row['kind'] != kind:
        from data_agent.agent.publication.answer_references import _fail
        _fail('kind', '来源引用类型与当前用途不一致。')
    return deepcopy(row)


_REUSABLE_REQUIREMENT_REF = 'same_payload_requirement_v1'
_REUSABLE_BASELINE_FIELDS = frozenset({'answer_id','session_id','turn_id','content_sha256',
    'body','source_requirement_ids','requirement_outcomes','published_products','requirements','data_identities'})
_REUSABLE_BASELINE_OPTIONAL = frozenset({'obligation_origins', 'published_text', 'claims'})
_REUSABLE_REQUIREMENT_REQUIRED = frozenset({'id','text','source_turn','claim_ids',
    'open_purposes','artifact_ids','gap','withdrawn'})
_REUSABLE_REQUIREMENT_OPTIONAL = frozenset({'context_claim_ids','product_claim_ids',
    'product_artifact_ids','product_effect_ids','effect_ids','source_request','pending_deliveries','uncovered_request_spans',
    'gap_context','verified_limits','answer_constraint','answer_style','request_root',
    'business_context','business_request','business_continuation','required_business_effects','necessary_scope','execution_boundary','inherited_answer',
    'required_delivery_contracts','required_delivery_refs','direct_product_refs','prior_delivery'})


def _complete_reusable_requirement_literal(value):
    return (isinstance(value,dict) and _REUSABLE_REQUIREMENT_REQUIRED.issubset(value)
        and isinstance(value.get('id'),str) and bool(value['id'].strip()))


def _known_reusable_requirement(value):
    return (_complete_reusable_requirement_literal(value)
        and set(value).issubset(_REUSABLE_REQUIREMENT_REQUIRED|_REUSABLE_REQUIREMENT_OPTIONAL))


def _reusable_requirement_reference_present(view):
    if not isinstance(view,dict) or not isinstance(view.get('reusable_answers'),list):return False
    return any(isinstance(item,dict) and _REUSABLE_REQUIREMENT_REF in item
        and not _complete_reusable_requirement_literal(item)
        for row in view['reusable_answers'] if isinstance(row,dict)
        for item in (row.get('requirements') if isinstance(row.get('requirements'),list) else []))


def _reusable_requirement_container(view, session_id=None):
    if not isinstance(view,dict):return None
    rows,slots=view.get('reusable_answers'),view.get('answer_slots')
    if not isinstance(rows,list) or not rows or not isinstance(slots,dict):return None
    if session_id is not None and (not isinstance(session_id,str) or not session_id.strip()):return None
    seen=set();expected={};owner=session_id
    for index,row in enumerate(rows):
        if (not isinstance(row,dict) or not _REUSABLE_BASELINE_FIELDS.issubset(row)
                or set(row)-_REUSABLE_BASELINE_FIELDS-_REUSABLE_BASELINE_OPTIONAL):return None
        if 'obligation_origins' in row and not isinstance(row['obligation_origins'],list):return None
        if any(not isinstance(row.get(k),str) or not row[k].strip()
               for k in ('answer_id','session_id','turn_id','content_sha256')):return None
        if row['answer_id'] in seen:return None
        seen.add(row['answer_id']);expected['answer_'+str(index)]=row['answer_id']
        if owner is None:owner=row['session_id']
        if row['session_id']!=owner:return None
        if (not isinstance(row['body'],str) or not isinstance(row['requirements'],list)
                or not isinstance(row['source_requirement_ids'],list)
                or not isinstance(row['requirement_outcomes'],list)
                or not isinstance(row['published_products'],list)
                or not isinstance(row['data_identities'],dict)):return None
    if set(slots)!=set(expected) or any(type(slots[k]) is not str or slots[k]!=v for k,v in expected.items()):return None
    return rows,slots,owner


def expand_reusable_answer_requirements(view, *, session_id=None):
    """Historical read-only codec for sealed same-payload-requirement wire.

    The producer of this wire retired with the single-composition catalogue;
    this copy decodes sealed originals for tests only and never runs in src.
    """
    from data_agent.agent.publication.contracts import ContractError, encode
    if not _reusable_requirement_reference_present(view):return view
    def reject(reason,path=()):
        raise ContractError('stale_answer_baseline',reason,path=path)
    container=_reusable_requirement_container(view,session_id)
    if container is None:reject('原答案引用的同次目录身份、字段或槽不可核。',['reusable_answers'])
    rows,slots,session=container
    positions={'answer_'+str(i):i for i in range(len(rows))}
    expanded=deepcopy(rows)
    for index,row in enumerate(rows):
        for position,item in enumerate(row['requirements']):
            if (not isinstance(item,dict) or _REUSABLE_REQUIREMENT_REF not in item
                    or _complete_reusable_requirement_literal(item)):continue
            path=['reusable_answers',index,'requirements',position]
            ref=item[_REUSABLE_REQUIREMENT_REF]
            if (set(item)!={_REUSABLE_REQUIREMENT_REF} or not isinstance(ref,dict)
                    or set(ref)!={'source_answer','requirement_index'}):
                reject('原答案必要范围引用形状不合法。',path)
            slot,offset=ref['source_answer'],ref['requirement_index']
            if type(slot) is not str or slot not in positions or type(offset) is not int or offset<0:
                reject('原答案必要范围引用必须使用本次槽和非负整数索引。',path)
            owner=positions[slot]
            if owner>=index:reject('原答案必要范围只能引用严格更早的原完整行。',path)
            target=rows[owner]
            try:same_source=encode(target['data_identities'])==encode(row['data_identities'])
            except (ValueError,TypeError):reject('原答案必要范围的原来源身份不可核。',path)
            if target['session_id']!=session or not same_source or offset>=len(target['requirements']):
                reject('原答案必要范围引用超出本次同源完整对象。',path)
            value=target['requirements'][offset]
            if not _known_reusable_requirement(value) or _REUSABLE_REQUIREMENT_REF in value:
                reject('原答案必要范围引用不能形成链、循环或未知对象。',path)
            expanded[index]['requirements'][position]=deepcopy(value)
    return {**view,'reusable_answers':expanded}
