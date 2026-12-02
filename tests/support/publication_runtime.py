"""Public-input model and session fixtures shared by publication contract tests."""
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
import json
from copy import deepcopy
from data_agent.agent.publication.contracts import digest, encode
from types import SimpleNamespace
from data_agent.agent.loop import AgentLoop as _NativeScopeLoop


def reference_slots(request):
    """Encode original evidence slots for the historical review fixtures."""
    from data_agent.agent.publication.review_sources import review_evidence_refs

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


def public_request_original(view, messages):
    """Read the original from this actual SDK's public message position."""
    from data_agent.agent.request_context import expand_request_source
    source = expand_request_source(view['request_source'], messages)
    original = [span['text'] for span in source['spans'] if span['ref'] == source['message_ref']]
    assert len(original) == 1
    return source['message_ref'], original[0]


def kernel_request_frame(loop, tool_names, content='执行当前明确的测试操作；保持原来源、权限与确认约束。', *, proposed=()):
    """Canonical inputs for kernel tests; no model or execution bypass.

    Normal SDK/app fixtures still exercise their own request construction.
    The only scope this adds is the host grant every real request receives at
    its start; guard-race tests still observe the real pre/guard/post checks.
    """
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.request_context import ensure_request_root, request_source_view, public_request_source, stage_local_sources
    from data_agent.session.history import save_session
    from data_agent.tools.registry import tool_search
    import json
    if loop.context.analysis_state is None:
        loop.context.analysis_state=AnalysisSessionState(loop.session_id)
    if not any(m.get('role')=='user' and m.get('request_id') for m in loop.messages):
        loop._reset_turn_tracking()
        from uuid import uuid4
        loop.messages.append({'role':'user','request_id':'msg_'+uuid4().hex,'content':content})
    if loop.context.turn_state is None:
        from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
        loop.context.turn_state=TurnExecutionState(ToolExecutionBudget(profile='analysis'))
    # Persist the original before building the tool view. When this loop carries a
    # project, the first durable write also establishes it: a later real save must not
    # read as a project change (the host protects an existing session's project).
    meta={"publication_schema":CURRENT_ANSWER_SCHEMA}
    if loop.context.project_name:
        meta["project_name"]=loop.context.project_name
    save_session(loop.messages,loop.session_id,extra_meta=meta,merge_protect=False)
    loop._last_jsonl_idx=len(loop.messages)
    ensure_request_root(loop)
    loop._grant_session_sources()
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
        'model_view_schema': 'publication_model_view.v4',
        'request_source': public_request_source(loop._publication_request_source, loop._provider_messages() or [])}
    # One model round samples its surface once and admits every call of the
    # batch against that same list; the kernel fixture mirrors it.
    loop._round_tools_cache=loop._project_tools_for_round()
    frame=RequestFrame.capture(loop,tools=loop._round_tools_cache)
    loop._active_request_frame=frame
    if proposed:
        frame.bind_proposed_actions(proposed)
    return frame


def kernel_response(loop, calls):
    """Bind a controlled kernel response with the same local frame binder."""
    from data_agent.llm.client import Response,bind_request_frame
    frame=kernel_request_frame(loop,[call.name for call in calls], proposed=calls)
    with bind_request_frame(frame):
        return Response(tool_calls=calls)

def native_tool_receipt(loop,route,name,arguments,*,call_id=None,before_execute=None,result_kind="data"):
    """Cross-interface kernel fixture with real admission, never a fixture plan."""
    import json
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.turns import admit_native_call, bind_turn_owner
    from data_agent.agent.publication.contracts import ContractError
    from uuid import uuid4
    arguments=deepcopy(arguments)
    if name in {'start_analysis', 'continue_analysis'}:
        # Typed result obligations exited with the ledger (P1-01); sources bind via datasets.
        arguments.pop('obligations', None)
    call=ToolCall(call_id or 'cross_interface_'+uuid4().hex,name,deepcopy(arguments))
    try:
        frame=kernel_request_frame(loop,[name], proposed=[call])
    except ContractError as error:
        return '',error.as_tool_error(phase='admission')
    before={r['id'] for r in loop.context.analysis_state.tool_receipts}
    if route=='automatic':
        if before_execute is not None:raise ValueError('Use the explicit direct/registry entry observer for component transactions')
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
    # The one admission/execution/receipt owner serves every route (plan
    # appendix B.1): admission, the input transaction, the physical execution,
    # the receipt, output compaction and the post-scope refresh are the owner's.
    #
    # The assistant message goes first, exactly as the automatic route does. The
    # owner records a tool result against that call id; a result without its
    # call is an orphan the provider copy drops, which would make the call
    # invisible to later rounds.
    loop.messages.append({'role':'assistant','content':'','tool_calls':[{'id':call.id,'type':'function',
        'function':{'name':name,'arguments':json.dumps(arguments,ensure_ascii=False)}}]})
    # The three entries differ only in how the producer is invoked. ``direct``
    # calls the producer's own function; ``registry`` goes through the
    # registry's adapter; ``automatic`` is the loop's normal dispatch. Admission,
    # the input transaction, the receipt and the post-scope are the same owner
    # in all three.
    executor = None
    raw_result = {}
    if route == 'direct':
        definition = registry.get(name)
        assert definition is not None, name
        def executor(_name, params):
            # The producer's own return, kept verbatim for the observer; the
            # owning transaction still needs the normalized contract, so the
            # adapter's result is what the owner receives.
            produced = definition.func(**params)
            raw_result['value'] = produced
            from data_agent.tools.registry import _to_tool_result
            return _to_tool_result(produced)
    events=loop._invoke_tool(call,0,frame,on_dispatch=before_execute,executor=executor)
    receipt=next((r for r in loop.context.analysis_state.tool_receipts if r['id'] not in before),None)
    suspension=next((event for event in events if event['type']=='suspended'),None)
    if suspension is not None:
        return '',{'status':'suspended',**suspension}
    if receipt is not None:
        from data_agent.config import get_config
        import hashlib
        from data_agent.tools.registry import ToolResult
        path=get_config().sessions_resolved/loop.session_id/receipt['detail_ref']['path']
        raw=path.read_bytes()
        assert 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
        data=json.loads(raw)
        # The producer's own result travels on the owner's tool_result event.
        # Rebuilding it from the receipt loses artifacts, suggested_next and the
        # real type - that reconstruction was the Q08 defect, not the contract.
        native=next((event.get('native') for event in reversed(events)
                     if event.get('type')=='tool_result' and event.get('native') is not None), None)
        if result_kind in ('native','tool'):
            assert isinstance(native,ToolResult), 'the owner must expose its real producer result'
            if result_kind == 'native' and route == 'direct' and 'value' in raw_result:
                # ``direct`` asked for the producer's own return observes it.
                # A caller that asked for a ToolResult still gets one on every
                # route, so this distinction never changes what a witness reads.
                return receipt['id'], raw_result['value']
            return receipt['id'],native
        return receipt['id'],data
    # No receipt: the call was refused. Return the error the owner published,
    # with its full shape (error_type / phase / fault_scope / recoverability /
    # path), taken from the tool message the owner wrote for this call id.
    message=next((m for m in reversed(loop.messages) if m.get('tool_call_id')==call.id),None)
    try:
        payload=json.JSONDecoder().raw_decode((message or {}).get('content') or '')[0]
    except (ValueError,TypeError,KeyError,json.JSONDecodeError):
        payload=None
    if isinstance(payload,dict):
        if 'error_type' in payload or 'code' in payload:
            if result_kind in ('native','tool'):
                # A refused call still carries the producer's error result;
                # the caller asked for a ToolResult, so give it that type.
                from data_agent.tools.registry import ToolResult
                return '', ToolResult(summary=json.dumps(payload, ensure_ascii=False), data=payload)
            return '',payload
            return '',payload
        issue=(message or {}).get('tool_issue')
        if issue is not None:
            return '',issue
    failure=next((event for event in events if event['type'] in {'error','tool_issue'}),None)
    return '',(failure or {'error':'no receipt','error_type':'no_receipt'})


def native_method_result(loop, name, arguments, *, route='registry'):
    """Method-family fixture through real admission, dispatch and receipts.

    Callers own original data, business scope and independent numeric oracles.
    This adapter never grants a file, rewinds a request or alters a source.
    Invalid public parameters enter the normal dispatch validation boundary.
    """
    import json
    from data_agent.tools.registry import registry, ToolResult
    assert name not in {'load_data','reload_data','load_sql','read_file','list_files'}
    tool=registry.get(name)
    actual_route='automatic' if tool.argument_errors(arguments) else route
    _,result=native_tool_receipt(loop,actual_route,name,arguments,result_kind="tool")
    # Retain the real summary and artifacts for chart/file consumers. Invalid
    # public input can return before the producer and therefore has only data.
    return result if isinstance(result,ToolResult) else ToolResult(
        summary=json.dumps(result,ensure_ascii=False,allow_nan=False),data=result)


def native_method_call(loop, tool_name, *args, **kwargs):
    """The direct entry's public JSON result, as every caller of this helper expects.

    Callers parse this text (125 sites). A rich ToolResult, with its native
    ``artifacts``/``data``, belongs to ``native_method_result``; mixing the two
    contracts here made a success look like a type error.
    """
    import inspect,json
    from data_agent.tools.registry import registry,ToolResult
    definition=registry.get(tool_name)
    bound=inspect.signature(definition.func).bind(*args,**kwargs)
    arguments=dict(bound.arguments)
    if definition.argument_errors(arguments):
        return native_method_result(loop,tool_name,arguments,route='automatic').summary
    _,result=native_tool_receipt(loop,'direct',tool_name,arguments,result_kind='native')
    if isinstance(result,ToolResult):
        return result.summary
    return result if isinstance(result,str) else json.dumps(result,ensure_ascii=False)


def native_operation_request(loop, content, tool_names, *, proposed=()):
    """Original canonical operation for kernel effect tests; no fixture plan."""
    from data_agent.agent.execution_control import TurnExecutionState,ToolExecutionBudget
    from data_agent.agent.request_context import ensure_request_root
    loop._reset_turn_tracking()
    loop.context.turn_state=TurnExecutionState(ToolExecutionBudget(profile='analysis'))
    from uuid import uuid4
    loop.messages.append({'role':'user','content':content,'request_id':'msg_'+uuid4().hex})
    loop._publication_turn_id='turn_'+uuid4().hex
    frame=kernel_request_frame(loop,tool_names,content,proposed=proposed)
    if type(loop.client) is object:
        loop.client=_NativeProductModel('',None,None,{},[],expected_root_kind='operation')
    return ensure_request_root(loop)


def host_name_local_sources(loop, arguments):
    """The fixture host names the exact files an explicit local input will read.

    This is the same rule production ``/data`` follows: the host that starts the
    request states which local files this request may read. It is not a model
    grant; a path the host never named stays refused.
    """
    from pathlib import Path
    from data_agent.agent.request_context import stage_local_sources
    from data_agent.tools.data_io import _resolve_source
    named=[]
    tools=arguments if isinstance(arguments,(list,tuple)) else [arguments]
    for arguments in tools:
        if not isinstance(arguments,dict):
            continue
        connection=arguments.get('connection_string')
        source=arguments.get('source')
        if isinstance(source,str) and source and not source.startswith('upload:'):
            try:
                path=Path(source).resolve()
                if not path.is_file():
                    path=_resolve_source(source).resolve()
            except (OSError,ValueError):
                continue
            if path.is_file():named.append(str(path))
        elif isinstance(connection,str) and connection:
            named.extend(_sqlite_database_paths(connection))
    if named:
        stage_local_sources(loop,named)


def _sqlite_database_paths(connection):
    """The real file behind a SQLite connection string, if it has one."""
    from pathlib import Path
    import sqlalchemy
    try:
        url=sqlalchemy.engine.make_url(connection)
    except (ValueError,TypeError):
        return []
    if url.get_backend_name()!='sqlite' or url.database in (None,'',':memory:'):
        return []
    try:
        path=Path(url.database).resolve()
    except (OSError,ValueError):
        return []
    return [str(path)] if path.is_file() else []


def request(loop,content,delivery=None,kind="result",purposes=None):
    """Canonical request plus independent component delivery oracles.

    Kind is a fixture description; it supplies no execution authority. Native
    admission and the original one review own actual permission and coverage.
    """
    from tests.support.source_units import unit_request
    root=unit_request(loop,content,delivery)
    if purposes is None and kind in {'knowledge','interpretation','limitation','conditional_action'}:
        purposes=[kind]  # Explicit component oracle, never inferred from prose.
    if purposes:
        root['purposes']=deepcopy(purposes)
        loop.context.analysis_state.save()
    return root


def review_proposal_shape(proposal):
    """Current lean declaration shape from explicit fixture intent only."""
    from data_agent.agent.delivery_contracts import normalize_delivery
    # Canonicalize the public shape of the explicit test declaration only.
    # Original business intent and numerical/method oracles remain test input.
    canonical = normalize_delivery(dict(requirement_id='finite_fixture', label='finite fixture',
        kind=proposal['kind'], scope=deepcopy(proposal['scope'])))
    scope = canonical['scope']
    if proposal['kind']=='operation':
        action = scope.pop('operation')
        scope['operation_action'] = action['action']
    return {'kind': proposal['kind'], 'scope': scope}


def declare_review_original(owner, *, original, proposals=()):
    """Register an explicit test input before dispatch; never inspect model frames.

    Fixed SDK authors expose only their explicitly configured input whitelist.
    This helper reads no transport internals, audit payload, workspace or main
    request cache; callers supply original test input before normal dispatch.
    """
    assert isinstance(original,str) and original
    authors=(owner.client,owner.auxiliary_llm_client) if isinstance(owner,_NativeScopeLoop) else (owner,)
    for author in authors:
        if isinstance(author,AppClient):author=author.native
        if isinstance(author,_NativeProductModel):
            author.review_originals.add(original)
            author.review_proposals.update(encode(review_proposal_shape(proposal)) for proposal in proposals)
        elif isinstance(getattr(author,'fixture_review_originals',None),set):
            author.fixture_review_originals.add(original)
            if isinstance(getattr(author,'fixture_review_proposals',None),set):
                author.fixture_review_proposals.update(encode(review_proposal_shape(proposal)) for proposal in proposals)


def rejected_untyped_terminal(loop, raw):
    """Current terminal admission and fault owner; no raw publish adapter."""
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft,record_terminal_failure
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response
    from data_agent.agent.request_context import ensure_request_root
    ensure_request_root(loop)
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round())
    loop._active_request_frame=frame
    response=Response(text=raw);response.request_frame=frame
    try:return prepare_terminal_draft(loop,response)
    except ContractError as exc:
        record_terminal_failure(loop,response,exc)
        raise


def native_terminal_draft(loop, *, product_refs=(), extra_slots=(), content=()):
    """Submit explicitly selected kernel products through the current typed B.

    This is an admission fixture, not a main-model or whole-chain witness.
    It obtains the actual offered frame and never constructs a snapshot.
    """
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.llm.client import Response, ToolCall
    import json
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    wanted = set(product_refs)
    catalogue = model_product_slots(json.loads(frame.view_json))
    slots = [slot for slot, row in catalogue.items() if (row['kind'], row['ref']) in wanted]
    assert {(catalogue[slot]['kind'], catalogue[slot]['ref']) for slot in slots} == wanted
    from tests.support.markdown_emitter import markdown_from_typed
    response = Response(text=markdown_from_typed(
        {'content': list(content), 'products': slots + list(extra_slots)}))
    response.request_frame = frame
    return prepare_terminal_draft(loop, response)


def draft(snapshot):
    host=snapshot.as_dict()
    requirements=[r for r in host['requirements'] if not r['withdrawn']]
    # This fixed author selects the original fixture's explicit duties, not
    # every produced value. Semantic root duties stay unadjudicated until the
    # actual one review; they are not host-mandatory claim_ids.
    from tests.support.component_drafts import selected_product_ids
    chosen=selected_product_ids(host)
    parts=[{'kind':kind,'ref':item['id']} for key,kind in
        (('claims','claim'),('artifacts','artifact'),('effects','effect'))
        for item in host.get(key,[]) if item['id'] in chosen[kind]]
    return encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{
        'requirement_ids':[r['id'] for r in requirements],'parts':parts}],'issues':[]})


class AppClient:
    """Fixture setup plus public-native proposals; no retired plan tool."""
    def __init__(self, loop, tool=None, args=None, *, preparatory_calls=()):
        self.loop, self.tool, self.args, self.called = loop, tool, args, 0
        if tool == 'describe_dataset' and args is not None:
            args = dict(args, record_count=True, sum_columns=args.get('sum_columns', []))
        self.native = _NativeProductModel('回归描述变量间的条件关系，不证明因果。', None, tool, args, [], preparatory_calls,
            product_filters=([{'kind':'claim','tool':'describe_dataset','dataset':args['name'],'statistic':'rows'}]+[{'kind':'claim','tool':'describe_dataset','dataset':args['name'],'statistic':'sum','metric':metric} for metric in args.get('sum_columns',[])])
                if tool == 'describe_dataset' else None)
        if preparatory_calls:
            self.native.coalesce_tools = {name for name, _ in self.native.actions}

    def chat_once(self,messages,system='',response_format=None,**kw):
        assert response_format=={'type':'json_object'}
        return self.chat(messages,system=system,**kw)
    def chat(self, *args, **kwargs):
        self.called += 1
        return self.native.chat(*args, **kwargs)

    def stream_chat_structured(self, *args, **kwargs):
        from data_agent.llm.client import StreamTextDelta, StreamComplete
        response = self.chat(*args, **kwargs)
        if response.text: yield StreamTextDelta(response.text)
        yield StreamComplete(response)


class _NativeProductModel:
    """One public-only model fixture; never reads state, receipts or workspace."""
    def __init__(self,content,dataset,tool,args,specs,preparatory_calls=(),*,expected_result_available=None,expected_root_kind=None,terminal_content=None,batch_actions=True,product_filters=None,necessary_scope_proposal=None,reload_targets=(),review_original=None,review_proposals=()):
        self.content,self.dataset,self.tool,self.args,self.specs=content,dataset,tool,args,specs
        self.review_originals={review_original} if review_original is not None else set()
        # In a data/action fixture, content is the constructor's original
        # input, supplied by the test before any main or review request.
        # Isolated knowledge output remains separately guarded as prose.
        if tool is not None and content: self.review_originals.add(content)
        self.review_proposals={encode(review_proposal_shape(proposal)) for proposal in [*specs,*review_proposals]}
        self.review_texts=set()
        self.review_presentations=set()
        self.review_execution_data=set()
        self.terminal_content=deepcopy(terminal_content)
        self.product_filters=deepcopy(product_filters)
        # Products the fixed author selected by its own specs; read by witnesses after a turn.
        self.spec_selected=[]
        self.necessary_scope_proposal=deepcopy(necessary_scope_proposal)
        self.batch_actions=batch_actions
        self.coalesce_tools=frozenset()
        self.group_discoveries=set()
        self.reload_targets=frozenset(reload_targets)
        self.preparatory_calls=list(preparatory_calls)
        self.review_hypotheses=set()
        self.review_titles=set()
        for name,values in [*self.preparatory_calls,*([(tool,args)] if tool else [])]:
            if name=='create_chart' and isinstance(values,dict):self.review_titles.add(values.get('title','Chart'))
            candidates=values.get('candidates') if name=='propose_hypotheses' and isinstance(values,dict) else None
            for candidate in candidates if isinstance(candidates,list) else ():
                if isinstance(candidate,dict) and isinstance(candidate.get('statement'),str):
                    self.review_hypotheses.add(candidate['statement'])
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
        self.actions=[(name, unit_args(name, arguments)) for name, arguments in self.preparatory_calls]
        if tool:self.actions.append((tool, self.args))
        self.audit_requests=[]
        self.expected_result_available = expected_result_available
        self.expected_root_kind = expected_root_kind or ('operation' if specs and all(d['kind']=='operation' for d in specs)
            else 'result' if tool else 'explanation')
        operations={s.get('scope',{}).get('operation',{}).get('action') for s in specs}
        if self.product_filters is None and tool and self.expected_root_kind=='operation' and operations=={tool}:
            self.product_filters=[{'kind':'effect','action':tool}]
        standalone_operations = bool(specs) and all(d['kind']=='operation' and not d['scope'].get('datasets') for d in specs)
        self.source_free_operations = standalone_operations
        self.terminal_requests = set()
        self.request_sources = []
        self.request_source_messages = []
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
    def validate_review_input(self, view):
        """Only explicit fixture originals, prose and candidates may receive votes."""
        for part in view['parts'].values():
            if part['kind']=='request':
                originals={value.partition('\n分析文件: ')[0] for value in self.review_originals}
                supplied=part['text'].partition('\n分析文件: ')[0]
                if part.get('purpose')=='business_obligation':
                    assert supplied and any(supplied in original for original in originals), 'Unknown business proposal origin'
                    assert encode(part['scope']['business_obligation']) in self.review_proposals, 'Unknown business proposal kind/scope cannot be accepted by a fixed author'
                else:
                    assert supplied in originals, 'Unknown original cannot be accepted by a fixed author'
            elif part['kind']=='text':
                authored=[*self.review_texts,*[row.get('text') for row in self.terminal_content or () if isinstance(row,dict)]]
                if not self.tool and self.content:authored.append(self.content)
                assert part['text'] in authored, 'Unknown open text cannot be accepted by a fixed author'
            elif part['kind']=='hypothesis':
                assert part['text'] in self.review_hypotheses or part['text'] in getattr(self,'hypothesis_relations',{}), 'Unknown hypothesis cannot be accepted by a fixed author'
            elif part['kind'] in {'style','constraint'}:
                if part.get('purpose') in {'chart_presentation'}:
                    assert part['text'] in self.review_titles, 'Unknown chart title cannot be accepted by a fixed reviewer'
                elif part.get('purpose')=='product_presentation':
                    position=part['presentation_position']
                    if position.get('readonly'):
                        from data_agent.agent.publication.contracts import digest
                        assert position['role']=='execution_data' and part['text']==position['original_text']
                        assert position['source_binding']['content_sha256']==digest(part['text'])
                        # Unknown originals receive a gap below. Only fixture
                        # values declared before dispatch may receive accept.
                        continue
                    expected={key:position[key] for key in ('owner','path','role')}
                    assert encode(dict(expected,text=part['text'])) in self.review_presentations, 'Unknown presentation position/text cannot be accepted by a fixed reviewer'
                elif part.get('purpose')=='source_scale_declaration':
                    assert any(part['text'] in original for original in self.review_originals), 'Unknown source declaration origin'
                else:
                    assert part['text'].partition('\n分析文件: ')[0] in {value.partition('\n分析文件: ')[0] for value in self.review_originals}
            else:
                raise AssertionError('No fixed verdict author for this part kind')

    def review_live(self, view):
        """Fixed transport verdicts. Test-specific semantics stay in the test."""
        from data_agent.llm.client import Response
        self.validate_review_input(view)
        self.audit_requests.append(deepcopy(view))
        decisions = {}
        for slot, part in view['parts'].items():
            row = {'disposition': 'gap' if part['kind']=='request' and part.get('purpose')!='business_obligation' and self.expected_result_available is False else 'accept',
                   'reason': '固定作者验证开放段传输'}
            if part.get('presentation_position',{}).get('readonly') and part['text'] not in self.review_execution_data:
                row.update(disposition='gap',reason='该执行数据没有本固定作者预先声明的独立原值，不作公开接受。')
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
        if is_publication_review(system):
            request=json.loads(messages[-1]['content'])
            from data_agent.agent.publication.review_contract import PROTOCOL
            assert request.get('protocol')==PROTOCOL, 'Retired review requests cannot reach this author.'
            return self.review_live(request)
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
        self.original_request_source=deepcopy(view['request_source'])
        _, self.original_request=public_request_original(view, messages)
        self.request_sources.append(deepcopy(self.original_request_source))
        self.request_source_messages.append(deepcopy(messages))
        self.step+=1
        # Direct-client tests receive LLMClient's flat tool definitions; raw
        # transport tests receive the actual SDK function envelope.
        offered={(t['function'] if 'function' in t else t)['name'] for t in tools or []}
        # Tickets are metadata. Only this author's explicit load proposal can
        # produce a dataset; seeing a suggested alias is never a load receipt.
        pending_uploads = [(name, ticket) for name, ticket in self.tickets.items()
                           if name not in self.loaded_names]
        loading = bool(pending_uploads or self.ticket and self.dataset and not self.loaded)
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
            # The fixed author names every product it shows. The host offers
            # products and no longer registers default (must-answer) ones.
            chosen=getattr(self,'choose',None)
            if callable(chosen):
                selected=public_product_slots(view,chosen)
            elif self.product_filters is None and self.specs:
                # The host marks no default product: the author names what its specs describe.
                selected=spec_product_slots(view,self.specs)
                self.spec_selected=list(selected)
            else:
                selected=public_product_slots(view,self.product_filters)
                self.spec_selected=[]
            from tests.support.markdown_emitter import markdown_from_typed
            return Response(text=markdown_from_typed({'content':content,'products':selected}))
        missing = name if name not in offered else None
        if self.batch_actions and not loading:
            missing=next((n for n,_ in self.actions if n not in offered),missing)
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
            if name in {'start_analysis','continue_analysis'} and args.get('obligations'):
                # Typed result obligations are retired; this author only binds sources.
                args={key:value for key,value in args.items() if key!='obligations'}
                if name=='start_analysis' and not args.get('datasets'):
                    raise AssertionError('A pure-operation start_analysis was a ledger step and has no current contract.')

            if name=='continue_analysis' and args.get('readback'):
                args=deepcopy(args)
                reference=args['readback'].get('source_ref')
                if reference=='$original_message': args['readback']['source_ref']=view['request_source']['message_ref']
                elif isinstance(reference,dict) and reference.get('message_ref')=='$original_message':
                    reference['message_ref']=view['request_source']['message_ref']
            if name=='curve_fitting' and (args.get('source_declaration') or {}).get('source_ref')=='$original_message':
                args=deepcopy(args)
                args['source_declaration']['source_ref']=view['request_source']['message_ref']
            if name=='create_chart' and args.get('evidence_ids')=='$source_count':
                selected=public_product_slots(view,[{'kind':'claim','tool':'describe_dataset',
                    'dataset':args['data'],'statistic':'rows'}])
                assert len(selected)==1,'The explicitly authored source count must be actually offered before the chart.'
                args={**args,'evidence_ids':model_product_slots(view)[selected[0]]['ref']}
            if name!='ask_user_question':return args
            authored=self.necessary_scope_proposal
            if args.get('necessary_scope'):
                try:authored=json.loads(args['necessary_scope'])
                except (ValueError,TypeError):authored=None
            if authored is None:return {key:value for key,value in args.items() if key!='necessary_scope'}
            # The host no longer registers a confirmed necessary scope. The
            # fixed author's scope proposal is the generic question it always
            # asked: one option per authored choice plus the revise option.
            choices=authored.get('choices') or [dict(value='confirm_scope',label='确认此完整范围')]
            options=[{'label':choice['label'],'value':choice['value']} for choice in choices]
            if not any(option['value']=='revise_scope' for option in options):
                options.append({'label':'需要修订范围','value':'revise_scope'})
            self.necessary_scope_proposal=None
            return {**{key:value for key,value in args.items() if key not in {'necessary_scope','options','multi_select','question'}},
                    'question':args.get('question') or '请确认本次原请求的完整必要范围。',
                    'options':options,'multi_select':bool(authored.get('multi_select'))}

        self.calls.append(name)
        args=scope_arguments(name,args)
        calls=[ToolCall('native_call_'+str(self.step),name,args)]
        if self.batch_actions and not loading:
            # An authored SDK response may carry several normal calls. The
            # actual loop still admits every call and commits writes serially.
            while (self.actions and self.actions[0][0] in offered
                    and (name!='ask_user_question' and self.actions[0][0]!='ask_user_question'
                         or name in self.coalesce_tools and self.actions[0][0] in self.coalesce_tools)
                    and (self.actions[0][0] in self.coalesce_tools)==(name in self.coalesce_tools)):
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
    def __init__(self, audience='plain', *, scope='turn'):
        super().__init__('', None, None, None, [], expected_root_kind='presentation')
        self.audience = audience
        self.scope = scope

    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        import json
        if is_publication_review(system):
            return super().chat(messages, system, tools, **kwargs)
        from data_agent.llm.client import Response, ToolCall
        view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
        self.original_request_source,self.original_request=public_request_original(view, messages)
        assert len(view['reusable_answers']) == 1, 'Fixture requires exactly its original baseline.'
        from tests.support.rewrite_author import read_first, rewrite_response
        pending_read = read_first(view, self, messages)
        if pending_read is not None:
            return pending_read
        return rewrite_response(view, source_answer=next(iter(view['answer_slots'])),
            audience=self.audience, scope=self.scope, content=self.terminal_content or [], call_id='native_rewrite')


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
    assert len(calls)==1 and 'arguments' not in calls[0],events
    call_id=calls[0]['tool_call_id']
    originals=[call for message in loop.messages if message.get('role')=='assistant'
        for call in message.get('tool_calls',[]) if call.get('id')==call_id]
    assert len(originals)==1 and originals[0]['function']['name']==tool
    assert json.loads(originals[0]['function']['arguments'])==arguments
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
    from data_agent.agent.publication.accepted_answers import read_answer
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
    assert not snapshot['claims'] and not snapshot['artifacts']
    inputs={r['id'] for r in loop.context.analysis_state.tool_receipts
            if r['tool_name']=='load_data' and r.get('request_requirement_id')==roots[0]['id']}
    assert all(e['action']=='load_data' and e['receipt_id'] in inputs for e in snapshot['effects'])
    original=[r for r in snapshot['requirements'] if r.get('request_root')]
    assert len(original)==1 and original[0]['id']==roots[0]['id']
    assert original[0]['source_request']==original[0]['text']==original_request
    outcomes=answer['requirement_outcomes']
    assert len(outcomes)==1 and outcomes[0]['requirement_id']==roots[0]['id']
    assert outcomes[0]['status'] in {'failed','not_computed'}
    kept=[part for part in answer['render_trace'] if part['disposition']=='accepted']
    assert kept and all(part['kind']=='gap' and part['requirement_ids']==[roots[0]['id']]
        and answer['body'][part['start']:part['end']]==span_text(answer, part) for part in kept)


def spec_product_slots(view, specs):
    """Offered slots of the products the fixed author's own specs describe (test-side matching).

    The host registers no duty for these specs. The author simply names what it
    asks for; unmatched specs select nothing.
    """
    return [slot for slot, row in model_product_slots(view).items() if any(_spec_matches(spec, row) for spec in specs)]


def _spec_matches(spec, row):
    kind, scope = spec.get('kind'), spec.get('scope') or {}
    target = row.get('target') or {}
    product = target.get('business_product') or {}
    if kind in {'chart', 'artifact'}:
        return row['kind'] == 'artifact'
    if kind == 'operation':
        return row['kind'] == 'effect'
    if kind not in {'measurement', 'table', 'series', 'fit', 'forecast', 'scenario'}:
        return False  # text purposes are written by the author, not selected products
    if row['kind'] != 'claim' or product.get('kind', kind) != kind:
        return False
    datasets = scope.get('datasets') or []
    if datasets and target.get('dataset') not in datasets:
        return False
    metrics = scope.get('metrics') or []
    actual_metrics = product.get('metrics') or ([target['metric']] if target.get('metric') else [])
    if metrics and not set(metrics) <= set(actual_metrics):
        return False
    if 'quantity' in scope and (product.get('quantity') or target.get('statistic')) != scope['quantity']:
        return False
    actual = product.get('parameters') or {}
    return not any(key in actual and actual[key] != value for key, value in (scope.get('parameters') or {}).items())


def public_product_slots(view, filters=None):
    """Author a fixed model's display using public metadata, separately from goals."""
    if filters is None:return list(model_product_slots(view))
    allowed={'kind','tool','dataset','statistic','metric','quantity','parameters','product_kind','action'}
    if not callable(filters) and any(set(wanted)-allowed for wanted in filters):raise ValueError('Unknown public product filter field')
    effects={e['id']:e for e in view.get('effects',[])+view.get('reusable_effects',[])}
    selected=[]
    for slot,p in model_product_slots(view).items():
        target=deepcopy(p.get('target',{}))
        if callable(filters):
            if filters(dict(p,target=target)):
                selected.append(slot)
            continue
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


def host_name_files_in_text(loop, content):
    """Name the files this request text itself refers to (the /data rule).

    A user who writes "reload m06_promo from input-persistence.csv" has named
    that file for this request; the host binds it by its actual bytes. A path the
    text never mentions is still not granted, so the model cannot widen scope.
    """
    import re
    from pathlib import Path
    from data_agent.config import get_config
    from data_agent.file_formats import DATA_EXTENSION_TO_FORMAT
    from data_agent.agent.request_context import stage_local_sources
    roots=[get_config().workspace_resolved,get_config().sessions_resolved,Path.cwd()]
    suffixes=set(DATA_EXTENSION_TO_FORMAT)|{'.sqlite','.sqlite3','.db'}
    named=[]
    for token in re.findall(r'[^\s，,。；;：:、（）()【】\[\]"\']+', content or ''):
        relative=Path(token)
        if relative.suffix.lower() not in suffixes:
            continue
        for candidate in [relative]+[root/relative for root in roots if not relative.is_absolute()]:
            try:
                resolved=candidate.resolve()
            except (OSError,ValueError):
                continue
            if resolved.is_file():
                named.append(str(resolved)); break
    if named:
        stage_local_sources(loop,named)


def prepare_original_request(loop,content):
    """Exercise real host preparation with a canonical original user message.

    No semantic decision, method plan or provider response is manufactured.
    """
    loop._reset_turn_tracking()
    request_id='original_entry_'+str(len(loop.messages))
    loop.messages.append({'role':'user','content':content,'request_id':request_id})
    host_name_files_in_text(loop,content)
    loop._prepare_analysis_turn(content)
    return next(r for r in loop.context.analysis_state.answer_requirements
        if r.get('request_root') and r.get('source_message_ref')==request_id)


def candidate_products(requirements, available, *, admissions=None):
    from data_agent.agent.publication.deliveries import product_admissions

    if admissions is None:
        admissions = product_admissions(requirements, available)
    return {key for key, owners in admissions.items()
            if any('candidate' in roles for roles in owners.values())}


def expand_answer_references(context):
    """Independent finite-author decoder; preserve every offered opaque slot."""
    from data_agent.agent.publication.answer_references import _fail
    from data_agent.agent.publication.answer_references import expand_reference_tables
    references=expand_reference_tables(context)
    roles, result = context.get('reference_roles', []), {}
    for slot, original in references.items():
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

