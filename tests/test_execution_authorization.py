"""Original request permission is independent of bad main proposals and review.

Fixed semantic decisions verify dispatch/ownership and raw SDK paths only.
"""
from tests.support.publication_runtime import native_tool_receipt
from tests.support.execution_authorization import FixedAuthorizationClient
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.execution_authorization import authorization_response,is_authorization_request
from tests.support.publication_runtime import _NativeProductModel,AppClient,public_request_original
from tests.test_unknown_first_answer_review import _sdk_transport

CONCEPT='只解释相关与因果，不计算我的数据'
EXPLANATION='相关描述变量共同变化，不能单凭关联证明因果；因果解释需要研究设计、混杂控制和可核依据。这里没有计算当前数据。'
ANALYSIS='请计算 orders 的实际记录数。'
STYLE_REQUEST='请先让我选择说明方式，再解释相关与因果；不要计算当前数据。'
LIMIT='尚未获得本次数据执行许可，未计算当前记录数，不能给出统计结果。'


@pytest.mark.parametrize('content,allowed',[
    ('检验orders的amount是否变化；同时保留竞争原因的未决边界。',True),
    ('检验orders的竞争性解释，证据不足时保留未知。',True),
    ('Test competing causes in orders; retain unresolved alternatives.',True),
    ('请用 orders 的数据比较两个可能的成因，逐个说明哪些证据支持或推翻它。',True),
    ('描述orders的amount变化。',False),
    ('描述orders；不要登记竞争假设，也不要检验竞争原因。',False),
    ('Describe orders; do not test competing explanations.',False),
])
def test_original_competing_reason_synonyms_preserve_independent_permission_boundary(engine,content,allowed):
    from tests.support.publication_runtime import kernel_request_frame
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.agent.execution_authorization import authorize_once, require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import ToolCall

    loop, _ = engine
    arguments={'data':'orders','candidates':[{'statement':'amount发生变化。',
        'claim_type':'descriptive','target_metrics':['amount']}]}
    # The sole semantic author supplies the independent original-input oracle.
    # The host enforces that decision without a second language parser.
    permitted = allowed
    loop.auxiliary_llm_client = FixedAuthorizationClient(permitted=('propose_hypotheses',) if permitted else ())
    frame = kernel_request_frame(loop, ['propose_hypotheses'], content)
    assert frame.request_id == loop.messages[-1]['request_id']
    authorize_once(loop, proposed=(ToolCall('hypothesis-original', 'propose_hypotheses', arguments),))
    if allowed:
        require_tool_permission(loop,'propose_hypotheses',arguments)
    else:
        with pytest.raises(ContractError) as failure:
            require_tool_permission(loop,'propose_hypotheses',arguments)
        assert failure.value.code=='execution_not_authorized'
    assert not loop.context.analysis_state.hypothesis_sets
    assert not loop.context.analysis_state.tool_receipts


def test_scoped_action_matches_executable_defaults_and_rejects_changed_argument(engine):
    from data_agent.agent.execution_authorization import authorization_needed, authorize_once, require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.llm.client import ToolCall
    from data_agent.session.history import save_session
    from tests.support.execution_authorization import FixedAuthorizationClient

    loop, _ = engine
    loop._reset_turn_tracking()
    loop.messages.append({'role': 'user', 'request_id': 'canonical_preview', 'content': '预览 orders 的前十条记录。'})
    save_session(loop.messages, loop.session_id, merge_protect=False)
    ensure_request_root(loop)
    assert authorization_needed(loop)
    author = FixedAuthorizationClient(permitted=('preview_data',),business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['inspection'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['orders']],
        'operations':['inspection'],
        'method_limits':[{'operation':'inspection','methods':['preview_data']}],
        'parameter_limits':[{'tool':'preview_data','parameter':'n','maximum':10}],
        'files':[],
        'answer_refs':[],
        'output_limits':[]})
    loop.auxiliary_llm_client = author
    authorize_once(loop, proposed=[ToolCall('preview', 'preview_data', {'name': 'orders'})])
    assert author.requests[0]['proposed_actions']['proposal_0']['action']['arguments']['n'] == 10
    require_tool_permission(loop, 'preview_data', {'name': 'orders', 'n': 10})
    with pytest.raises(ContractError, match='超出本请求'):
        require_tool_permission(loop, 'preview_data', {'name': 'orders', 'n': 11})
    from data_agent.agent.publication.turns import bind_turn_owner
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import kernel_request_frame
    frame = kernel_request_frame(loop, ['preview_data'])
    with bind_turn_owner(loop, frame):
        with pytest.raises(ContractError, match='准确派发原件'):
            registry.execute('preview_data', {'name': 'orders', 'n': 11})
    assert not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('fault', ['byte_sha', 'foreign_path'])
def test_prior_business_after_compaction_rejects_unverified_original_before_authorization(engine, fault):
    from types import SimpleNamespace
    from data_agent.agent.compact import compact_history, CompactState
    from data_agent.session.history import read_canonical_prefix, save_session, load_canonical_history
    from tests.test_n2_multiturn_context import fixed_client
    from tests.support.publication_runtime import NativeRewriteModel

    loop, cfg = engine
    dataset = 'authorization_orders'
    content = '加载为 authorization_orders 并计算实际记录数。'
    source = cfg.workspace_resolved / 'inbox' / 'authorization-original.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b'amount\n' + b'10\n' * 12)
    actions = [
        ('load_data', {'source': str(source), 'name': dataset}),
        ('start_analysis', {'datasets': [dataset]}),
        ('describe_dataset', {'name': dataset, 'record_count': True}),
    ]
    author = _NativeProductModel('', dataset, None, None, [], actions,
        batch_actions=True, authorization_permissions=tuple(name for name, _ in actions))
    author.coalesce_tools = set(author.authorization_permissions)
    import hashlib
    author.authorization_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['data_input','business_change','inspection'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in [str(source)]],
        'operations':['data_input','business_change','inspection'],
        'parameter_limits':[],
        'files':[{'path':str(source),
        'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop,original=content)
    events = list(loop.stream_turn(content))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    state = loop.context.analysis_state
    answer = accepted(loop)
    assert any(c['value'] == 12 for c in answer['source_snapshot']['claims']
               if c['target'].get('statistic') == 'rows')
    owner = next(r for r in state.answer_requirements if r.get('request_root'))
    original_ref = owner['source_message_ref']
    for index in range(12):
        loop.messages.extend([
            {'role': 'user', 'content': '保留历史轮次' + str(index), 'request_id': 'archive_tail_' + str(index)},
            {'role': 'assistant', 'content': '历史备注，不授予新权限。'}])
    compacted = compact_history(loop.session_id,
        SimpleNamespace(chat=lambda *a, **kw: SimpleNamespace(text='摘要不能代替原请求或授予执行权。')),
        loop.messages, CompactState())
    assert not any(m.get('request_id') == original_ref for m in compacted)
    marker = next(m for m in compacted if m.get('canonical_transcript'))
    transcript = marker['canonical_transcript']
    assert any(m.get('content') == content for m in read_canonical_prefix(loop.session_id, transcript, marker))
    original = cfg.sessions_resolved / loop.session_id / 'transcripts' / transcript['filename']
    raw = original.read_bytes()
    assert content in raw.decode('utf-8')
    if fault == 'byte_sha':
        original.write_bytes(raw + b'\n')
    else:
        # A readable, byte-identical file makes this a scope rejection rather
        # than an incidental missing-file rejection.
        outside = original.parent.parent / original.name
        outside.write_bytes(raw)
        transcript['filename'] = '../' + transcript['filename']
    reason = 'digest mismatch' if fault == 'byte_sha' else 'scope is invalid'
    with pytest.raises(ValueError, match=reason):
        read_canonical_prefix(loop.session_id, transcript, marker)
    save_session(compacted, loop.session_id, extra_meta={'publication_schema': CURRENT_ANSWER_SCHEMA}, merge_protect=False)
    loop.messages = load_canonical_history(loop.session_id).messages
    before = deepcopy(state.tool_receipts)
    requests = []
    class OriginalGuardProbe(NativeRewriteModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            from tests.support.execution_authorization import is_authorization_request
            from tests.support.publication_runtime import is_publication_review
            from data_agent.llm.client import Response,ToolCall
            if is_authorization_request(tools) or is_publication_review(system):
                return super().chat(messages,system=system,tools=tools,**kwargs)
            # The host must reject the bad original before C14 or dispatch.
            # The fixed main author does not read or repair the corrupt archive.
            return Response(tool_calls=[ToolCall('unverified_original_probe','describe_dataset',
                {'name':dataset,'record_count':True,'sum_columns':[]})])
    loop.client = loop.auxiliary_llm_client = fixed_client(OriginalGuardProbe('analyst'), requests)
    declare_review_original(loop,original='只调整刚才答案的表达，不重新计算。')
    events = list(loop.stream_turn('只调整刚才答案的表达，不重新计算。'))
    assert any(e['type'] == 'error' and 'requirement_archive_digest' in e.get('message', '') for e in events), events
    assert not requests
    assert state.tool_receipts == before
    # The rejected original is retained for diagnosis rather than repaired.
    assert original.read_bytes() == (raw + b'\n' if fault == 'byte_sha' else raw)
    if fault == 'foreign_path':
        assert outside.read_bytes() == raw


class PermissionClient:
    model_id='private/preauthorization-offline'
    max_tokens=65536
    def __init__(self, *, request=CONCEPT, permitted='none', bad=None, mode='normal', main=None, ask=False):
        self.request=request;self.permitted=permitted;self.bad=deepcopy(bad);self.mode=mode;self.main=main
        self.ask=ask;self.asked=False;self.after_authorization=None
        self.authorizations=[];self.main_views=[];self.offered_views=[];self.bad_requests=set();self.purposes=[]
        self.explanation_request=request in {CONCEPT,STYLE_REQUEST}
        self.review=_NativeProductModel(EXPLANATION,None,None,None,[],
            expected_result_available=self.explanation_request,
            expected_root_kind='explanation' if self.explanation_request else 'result', authorization_permissions='all')
        self.review.review_originals.add(request)
        self.review.review_texts.update({EXPLANATION,LIMIT})
        if main is not None:main.native.review_originals.add(request)
        target=main.native if main is not None else self.review
        self.fixture_review_originals=target.review_originals
        self.fixture_review_proposals=target.review_proposals
    def for_purpose(self,**_kwargs):return self
    def chat_once(self,messages,system='',response_format=None,**kwargs):
        assert response_format=={'type':'json_object'}
        return self.chat(messages,system=system,**kwargs)
    def chat(self,messages,system='',tools=None,**_kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in _kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from data_agent.llm.client import Response,ToolCall,HardRequestTimeout
        if is_authorization_request(tools):
            request=json.loads(messages[-1]['content']);self.authorizations.append(deepcopy(request))
            assert request['current_request']['text']==self.request
            source = request['current_request']
            assert all(set(row) == {'ref', 'start', 'end'} for row in source['spans'])
            assert any(row['ref'] == source['message_ref'] and row['start'] == 0
                       and row['end'] == len(self.request) for row in source['spans'])
            if self.mode=='provider_timeout':raise HardRequestTimeout('Controlled authorization deadline')
            if self.mode=='process_lost':raise LostAuthorizationCaller('Original caller lost after request dispatch')
            # The malformed duplicate must actually be returned, not fail while
            # constructing it from an empty deny response. This one negative
            # has an explicitly authored real base grant before duplication.
            response=authorization_response(request,permitted=('describe_dataset',) if self.mode=='duplicate_source' else self.permitted,
                business_scope=getattr(self,'business_scope',None))
            if self.mode=='unknown':
                response.tool_calls[0].arguments['business_scope']={'decision':'unknown',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':[],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in []],
        'operations':[],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
                response.tool_calls[0].raw_arguments=json.dumps(response.tool_calls[0].arguments,ensure_ascii=False)
            elif self.mode=='wrong_channel':response.tool_calls[0].name='submit_answer'
            elif self.mode=='raw_mismatch':
                response.tool_calls[0].raw_arguments=json.dumps({'business_scope':{},'reason':'Different actual SDK original'})
            elif self.mode=='duplicate_key':
                raw=response.tool_calls[0].raw_arguments
                response.tool_calls[0].raw_arguments=raw[:-1]+',"reason":"Duplicate original key"}'
            elif self.mode=='foreign_source':
                response.tool_calls[0].arguments['business_scope']['sources']=[{'source_ref':'another_request_source',
                    'operations':response.tool_calls[0].arguments['business_scope']['operations'],
                    'fields':None,'row_scope':None,'allow_derived':False}]
                response.tool_calls[0].raw_arguments=json.dumps(response.tool_calls[0].arguments)
            elif self.mode=='duplicate_source':
                source=next(iter(request['source_identities']))
                grant=next(row for row in response.tool_calls[0].arguments['business_scope']['sources'] if row['source_ref']==source)
                response.tool_calls[0].arguments['business_scope']['sources']=[grant,deepcopy(grant)]
                response.tool_calls[0].raw_arguments=json.dumps(response.tool_calls[0].arguments,ensure_ascii=False)
            elif self.mode=='wrong_shape':
                response.tool_calls[0].arguments={'reason':'current_request'}
                response.tool_calls[0].raw_arguments=json.dumps(response.tool_calls[0].arguments)
            if self.after_authorization:self.after_authorization()
            return response
        from tests.support.publication_runtime import is_publication_review
        if is_publication_review(system):
            return self.main.chat(messages,system=system,tools=tools) if self.main else self.review.chat(messages,system=system,tools=tools)
        view=json.loads(system.split('</accepted_answer_contract>\n',1)[1]);self.main_views.append(deepcopy(view))
        self.offered_views.append({(tool.get('function') or tool)['name'] for tool in tools or []})
        if self.main:return self.main.chat(messages,system=system,tools=tools)
        request_id=public_request_original(view, messages)[0]
        if self.ask and not self.asked:
            self.asked=True
            return Response(tool_calls=[ToolCall('original_question','ask_user_question',
                {'question':'请选择表达方式','options':['简短','详细']})])
        if self.bad and request_id not in self.bad_requests:
            self.bad_requests.add(request_id)
            return Response(tool_calls=[ToolCall('original_bad_proposal',self.bad[0],deepcopy(self.bad[1]),
                raw_arguments=json.dumps(self.bad[1],ensure_ascii=False))])
        content=EXPLANATION if self.explanation_request else LIMIT
        purpose='knowledge' if self.explanation_request else 'limitation'
        return Response(tool_calls=[ToolCall('final','submit_answer',{'content':[{'purpose':purpose,'text':content}],'products':[]})])
    def stream_chat_structured(self,*args,**kwargs):
        from data_agent.llm.client import StreamComplete
        yield StreamComplete(self.chat(*args,**kwargs))


def install(loop,author,route):
    if route=='direct':loop.client=loop.auxiliary_llm_client=author;return
    from data_agent.llm.client import LLMClient,_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    original=_sdk_transport(author)
    def transport(**kwargs):
        assert 'purpose' not in kwargs and 'request_frame' not in kwargs
        author.purposes.append(_request_purpose.get())
        return original(**kwargs)
    loop.client=LLMClient(model_id=author.model_id,max_tokens=65536,transport=transport,request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()


def run(loop,content,streaming):
    if streaming:
        declare_review_original(loop,original=content)
        events=list(loop.stream_turn(content))
        return ''.join(e['text'] for e in events if e['type']=='text_delta'),events
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    declare_review_original(loop,original=content)
    response=loop.run_turn_structured(content)
    assert not isinstance(response,SuspendedForConfirmation)
    return response.content,[]


def accepted(loop):
    from data_agent.agent.publication.accepted_answers import read_answer
    return read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])


CHOICE_REQUEST='请先让我选择 orders 的全部记录数或 amount 合计，再仅计算所选结果。'


def _confirmation_author(loop):
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    main = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}, authorization_permissions='all')
    main.native.actions.insert(0, ('ask_user_question', {'question': '本次只计算哪一项？', 'options': [{'label': '全部记录数', 'value': 'rows'}, {'label': '金额合计', 'value': 'amount'}]}))
    main.native.necessary_scope_proposal = {'choices': [{'value': 'rows', 'label': '全部记录数', 'results': [{'source_ref': '$original_message', 'meaning': 'orders全部记录的实际行数', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}}], 'explicit_limit_refs': ['$original_message']}, {'value': 'amount', 'label': '金额合计', 'results': [{'source_ref': '$original_message', 'meaning': 'orders的amount实际合计', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}], 'explicit_limit_refs': ['$original_message']}]}
    return PermissionClient(request=CHOICE_REQUEST, permitted=('start_analysis', 'ask_user_question', 'describe_dataset'), main=main)


@pytest.mark.parametrize('route',['direct','sdk'])
@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('bad',[
    ('describe_dataset',{'name':'orders'}),
    ('run_python',{'code':"get_dataset('orders')['amount'].sum()"}),
])
def test_original_consultation_bad_proposals_cannot_dispatch_before_registry(engine,monkeypatch,route,streaming,bad):
    from data_agent.tools.registry import registry
    loop,_=engine;original=loop.context.workspace._publication_data_identity('orders')
    dispatched=[];execute=registry.execute
    def spy(name,args):dispatched.append((name,deepcopy(args)));return execute(name,args)
    monkeypatch.setattr(registry,'execute',spy)
    author=PermissionClient(bad=bad);install(loop,author,route)
    body,events=run(loop,CONCEPT,streaming, authorization_permissions='all')
    assert dispatched==[] and not loop.context.analysis_state.tool_receipts
    assert not hasattr(loop.context.analysis_state,'analysis_plan') and not loop.context.analysis_state.active_business_requirement_id
    assert loop.context.workspace._receipt_identity_matches('orders',original)
    first_offered = bad[0] in author.offered_views[0]
    assert first_offered == (bad[0] == 'describe_dataset')
    assert len(author.authorizations) == int(first_offered) and len(author.review.audit_requests) == 1
    assert author.bad_requests and len(author.main_views)==2
    if first_offered:
        proposal, = author.authorizations[0]['proposed_actions'].values()
        assert proposal['name'] == bad[0] and proposal['action']['arguments']['name'] == 'orders'
    answer=accepted(loop)
    assert body==answer['body'] and EXPLANATION in body
    assert answer['audit_status']=='reviewed' and not answer['source_snapshot']['claims']
    assert answer['requirement_outcomes'][0]['status']=='answered'
    errors=[m['tool_issue'] for m in loop.messages if m.get('role')=='tool' and m.get('name')==bad[0]]
    assert len(errors) == 1 and errors[0]['code'] == (
        'execution_not_authorized' if first_offered else 'tool_not_offered')
    if streaming:
        assert not [e for e in events if e['type'] in {'error','suspended'}]
        progress=[e for e in events if e['type']=='tool_call']
        assert [(e['tool_call_id'],e['name']) for e in progress]==[('original_bad_proposal',bad[0])]
        assert all('arguments' not in e and e['progress_label'] for e in progress)
        proposal=next(call for message in loop.messages for call in message.get('tool_calls',[])
                      if call['id']=='original_bad_proposal')
        assert proposal['function']['name']==bad[0] and json.loads(proposal['function']['arguments'])==bad[1]
    if route=='sdk':
        assert author.purposes.count('execution_authorization') == int(first_offered)
        assert author.purposes.count('publication_review')==1


@pytest.mark.parametrize('route', ['direct', 'sdk'])
@pytest.mark.parametrize('streaming', [False, True])
def test_authorized_original_normal_count_still_runs_native_method_and_once_review(engine, route, streaming):
    loop, _ = engine
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    main = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}, authorization_permissions='all')
    author = PermissionClient(request=ANALYSIS, permitted=('start_analysis', 'describe_dataset'), main=main)
    install(loop, author, route)
    body, events = run(loop, ANALYSIS, streaming, authorization_permissions='all')
    answer = accepted(loop)
    assert len(author.authorizations) == 1 and answer['audit_status'] == 'reviewed'
    assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts] == ['describe_dataset']
    assert body == answer['body'] and answer['requirement_outcomes'][0]['status'] == 'answered'
    values = [c['value'] for c in answer['source_snapshot']['claims'] if c['label'] == '记录数']
    assert values == [12] and len(main.native.audit_requests) == 1
    owner, = [r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')]
    assert owner['original_text'] == ANALYSIS
    assert owner['source_data_identities']['orders'] == loop.context.workspace._publication_data_identity('orders')


@pytest.mark.parametrize('tamper', [False, True])
def test_loop_and_registry_share_decoding_but_recheck_actual_authorization_bytes(engine, tmp_path, monkeypatch, caplog, tamper):
    from inspect import getclosurevars
    from data_agent.agent.execution_authorization import read_authorization_original
    _dispatch_originals = getclosurevars(read_authorization_original).nonlocals['_dispatch_originals']
    from data_agent.tools.registry import registry
    from io import BytesIO
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session, stage_bound_uploads
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from tests.support.m05_transport import M05Transport, _original_prompts
    from tests.test_native_business_contracts import seed

    loop, cfg = engine
    seed(loop)
    assets = tmp_path / 'original-inputs'
    assets.mkdir()
    _write_fixtures(assets)
    filename = 'M01-sales.csv'
    author = M05Transport(original_calculation=_original_prompts()[0])
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096, transport=author, request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    first, rewrite, *_ = _original_prompts()
    execute = registry.execute
    observed = []

    def at_registry(name, args):
        if name != 'preview_data':
            return execute(name, args)
        cache, verified = _dispatch_originals.get()
        originals = {path: id(value) for (path, sha), value in cache.items()}
        proofs = {key: id(value[1]) for key, value in verified.items()}
        assert set(proofs) == {value for path, value in originals.items() if path.name == 'request.json'}
        assert {path.name for path in originals} == {'request.json', 'response.json'}
        path, = [p for p in originals if p.name == 'request.json']
        assert path.is_relative_to(cfg.sessions_resolved / loop.session_id)
        observed.append(originals)
        if tamper:
            raw = path.read_bytes()
            path.write_bytes(raw + b' ')
            try:
                return execute(name, args)
            finally:
                path.write_bytes(raw)
        output = execute(name, args)
        assert {path: id(value) for (path, sha), value in cache.items()} == originals
        assert {key: id(value[1]) for key, value in verified.items()} == proofs
        return output

    # Exact rewrites are read by their current host owner. Exercise the
    # still-live C14 decoder boundary with an explicit preview proposal.
    from data_agent.agent.execution_authorization import authorize_once, require_tool_permission
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import FixedAuthorizationClient
    from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt
    loop._reset_turn_tracking()
    dataset = 'orders'
    loop.messages.append({'role':'user','request_id':'decoder_preview',
                          'content':f'请查看 {dataset} 的前两行。'})
    loop._prepare_analysis_turn(loop.messages[-1]['content'])
    front = FixedAuthorizationClient(permitted=('preview_data',))
    loop.auxiliary_llm_client = front
    call = ToolCall('decoder_preview', 'preview_data', {'name':dataset,'n':2})
    frame = kernel_request_frame(loop, ['preview_data'])
    authorize_once(loop, proposed=[call])
    frame = kernel_request_frame(loop, ['preview_data'])
    require_tool_permission(loop, call.name, call.arguments)
    monkeypatch.setattr(registry, 'execute', at_registry)
    events = loop._invoke_tool(call, 0, frame)
    assert len(observed) == len(front.requests) == 1, [e.get('issue',e) for e in events if e['type'] in {'tool_issue','error'}]
    assert _dispatch_originals.get() is None
    rows = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'preview_data']
    failures = [m['tool_issue']['code'] for m in loop.messages
                if m.get('tool_call_id') == call.id and m.get('tool_issue')]
    if tamper:
        assert rows == [] and failures == ['execution_authorization_original']
    else:
        assert len(rows) == 1 and not failures
    with create_app().test_client() as http:
        ticket = http.post('/api/upload', data={'file': (BytesIO((assets / filename).read_bytes()), filename)})
    assert ticket.status_code == 200
    stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, [ticket.get_json()]))
    loop.auxiliary_llm_client = loop.client.for_purpose()
    run(loop, first, True, authorization_permissions='all')
    original = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    _, rewrite_events = run(loop, rewrite, True, authorization_permissions='all')
    assert not [e for e in rewrite_events if e['type'] == 'error']
    source = accepted(loop)['source_snapshot']
    assert {c['value'] for c in source['claims']} >= {12, 120}
    assert any(r.get('answer_baseline', {}).get('answer_id') == original['answer_id']
               for r in source['requirements'])
    assert original in loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('route',['direct','sdk'])
@pytest.mark.parametrize('streaming',[False,True])
@pytest.mark.parametrize('mode,status',[('unknown','decided'),('wrong_channel','rejected'),('wrong_shape','rejected'),('raw_mismatch','rejected'),('duplicate_key','rejected'),('foreign_source','rejected'),('duplicate_source','rejected')])
def test_closed_unknown_or_invalid_authorization_never_grants_data_execution(engine,route,streaming,mode,status):
    loop,_=engine
    author=PermissionClient(request=ANALYSIS,mode=mode,bad=('describe_dataset',{'name':'orders'}))
    install(loop,author,route);body,events=run(loop,ANALYSIS,streaming, authorization_permissions='all')
    assert len(author.authorizations)==1 and not loop.context.analysis_state.tool_receipts
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert root['execution_authorization']['status']==status
    scope=root['execution_authorization']['business_scope']
    assert (scope is None) if status!='decided' else scope['decision']=='unknown' and not scope['operations']
    first=accepted(loop)
    assert body==first['body'] and LIMIT in body and not first['source_snapshot']['claims']
    assert first['requirement_outcomes'][0]['status']!='answered'
    assert len(author.main_views)==2 and len(author.review.audit_requests)==1
    issue, = [m['tool_issue'] for m in loop.messages if m.get('tool_issue', {}).get('tool_name')=='describe_dataset']
    assert issue['code']=='execution_not_authorized'
    # Identical user text in a new request must qualify its own actual proposal.
    original_id = author.authorizations[0]['binding']['request_id']
    author=PermissionClient(request=ANALYSIS,mode=mode,bad=('describe_dataset',{'name':'orders'}))
    install(loop,author,route);body,events=run(loop,ANALYSIS,streaming, authorization_permissions='all')
    answer=accepted(loop)
    assert len(author.authorizations)==1 and not loop.context.analysis_state.tool_receipts
    assert LIMIT in body==answer['body'] and not answer['source_snapshot']['claims']
    assert answer['requirement_outcomes'][0]['status']!='answered'
    assert len(author.review.audit_requests)==1
    assert author.authorizations[0]['binding']['request_id'] != original_id


@pytest.mark.parametrize('route',['direct','sdk'])
@pytest.mark.parametrize('streaming',[False,True])
def test_provider_authorization_failure_stops_before_main_and_never_falls_back(engine,route,streaming):
    loop,_=engine;author=PermissionClient(mode='provider_timeout',bad=('describe_dataset',{'name':'orders'}));install(loop,author,route)
    body,events=run(loop,CONCEPT,streaming, authorization_permissions='all')
    message=body or next(e['message'] for e in events if e['type']=='error')
    assert message == 'HardRequestTimeout: Controlled authorization deadline'
    if streaming:
        assert [e['code'] for e in events if e['type']=='error']==['execution_authorization_failed']
    assert 'execution_authorization_storage' not in message
    assert len(author.authorizations)==1 and len(author.main_views)==1 and author.review.audit_requests==[]
    assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.accepted_answers
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert root['execution_authorization']['status']=='unavailable' and root['execution_authorization']['business_scope'] is None


@pytest.mark.parametrize('fault,route,streaming,phase',[
    ('mkdir','direct',False,'execution_authorization_original_mkdir'),
    ('open','sdk',True,'execution_authorization_original_write'),
    ('readback','direct',True,'execution_authorization_original_readback'),
    ('readback_mismatch','sdk',False,'execution_authorization_original_readback'),
])
def test_request_original_storage_failure_is_local_and_stops_before_any_physical_call(engine,monkeypatch,fault,route,streaming,phase):
    from pathlib import Path
    from data_agent.tools.registry import registry
    loop,cfg=engine;author=PermissionClient(bad=('describe_dataset',{'name':'orders'}));install(loop,author,route)
    original_dir=cfg.sessions_resolved.resolve()/loop.session_id/'request_execution_authorization'
    mkdir=Path.mkdir;open_file=Path.open;read_bytes=Path.read_bytes
    observed=[];errors=[];dispatched=[]
    def request_original(path):
        return (path.name=='request.json' and path.parent.parent==original_dir
                and path.parent.name.startswith('authorization_'))
    def failing_mkdir(path,*args,**kwargs):
        if path.parent==original_dir and path.name.startswith('authorization_'):
            observed.append((path/'request.json',None))
            raise OSError('Frozen request-original mkdir failure')
        return mkdir(path,*args,**kwargs)
    def failing_open(path,mode='r',*args,**kwargs):
        if request_original(path):
            assert mode=='xb'
            # A real filesystem conflict must retain the abandoned original;
            # opening the replacement still uses the production exclusive mode.
            abandoned=b'{"abandoned_request":true}\n'
            with open_file(path,'xb') as stream:stream.write(abandoned)
            observed.append((path,abandoned))
        return open_file(path,mode,*args,**kwargs)
    def failing_readback(path):
        raw=read_bytes(path)
        if request_original(path):
            observed.append((path,raw))
            if fault=='readback':
                raise OSError('Frozen request-original readback failure')
            return raw+b'\n'
        return raw
    run_events=loop._run_events
    def observe_events(*args,**kwargs):
        for event in run_events(*args,**kwargs):
            if event['type']=='error':errors.append(deepcopy(event))
            yield event
    execute=registry.execute
    def observe_execute(*args,**kwargs):
        dispatched.append((args,kwargs))
        return execute(*args,**kwargs)
    monkeypatch.setattr(loop,'_run_events',observe_events)
    monkeypatch.setattr(registry,'execute',observe_execute)
    # The only injected fault is the named request original's real filesystem
    # operation. Canonical history, state persistence and both turn adapters run.
    with monkeypatch.context() as storage:
        if fault=='mkdir':storage.setattr(Path,'mkdir',failing_mkdir)
        elif fault=='open':storage.setattr(Path,'open',failing_open)
        else:storage.setattr(Path,'read_bytes',failing_readback)
        body,events=run(loop,CONCEPT,streaming, authorization_permissions='all')
    assert len(observed)==len(errors)==1
    assert errors[0]['code']=='execution_authorization_storage' and errors[0]['phase']==phase
    assert '执行授权证据保存失败' in errors[0]['message'] and 'LLM 请求失败' not in errors[0]['message']
    assert errors[0]['message']==(next(e['message'] for e in events if e['type']=='error') if streaming else body)
    assert author.authorizations==author.review.audit_requests==[]
    assert len(author.main_views)==1
    assert author.purposes==(['main'] if route=='sdk' else [])
    assert not dispatched and not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.accepted_answers
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert 'execution_authorization' not in root
    path,raw=observed[0]
    assert not list(original_dir.glob('*/response.json')) and not list(original_dir.glob('*/failure.json'))
    if raw is None:
        assert not path.exists()
    else:
        # A failed verification must retain the original bytes; neither retry
        # nor a manufactured successful permission may replace the orphan.
        assert path.read_bytes()==raw
        if fault=='open':assert json.loads(raw)=={'abandoned_request':True}
        else:assert json.loads(raw)['input']['current_request']['text']==CONCEPT


def test_response_original_save_failure_stops_after_one_authorization_without_reusing_permission(engine,monkeypatch):
    import hashlib
    from pathlib import Path
    loop,cfg=engine;author=PermissionClient(bad=('describe_dataset',{'name':'orders'}));install(loop,author,'sdk')
    original_dir=cfg.sessions_resolved.resolve()/loop.session_id/'request_execution_authorization'
    open_file=Path.open;observed=[]
    def failing_response_open(path,mode='r',*args,**kwargs):
        if path.name=='response.json' and path.parent.parent==original_dir:
            assert mode=='xb'
            observed.append(path)
            raise PermissionError('Frozen response-original save failure after authorization')
        return open_file(path,mode,*args,**kwargs)
    with monkeypatch.context() as storage:
        storage.setattr(Path,'open',failing_response_open)
        _,events=run(loop,CONCEPT,True, authorization_permissions='all')
    errors=[e for e in events if e['type']=='error']
    assert len(observed)==len(errors)==1
    assert errors[0]['code']=='execution_authorization_storage'
    assert errors[0]['phase']=='execution_authorization_original_write'
    assert '执行授权证据保存失败' in errors[0]['message'] and 'LLM 请求失败' not in errors[0]['message']
    assert len(author.authorizations)==1 and author.purposes==['main','execution_authorization']
    assert len(author.main_views)==1 and not author.review.audit_requests
    assert not [e for e in events if e['type']=='tool_call']
    assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.accepted_answers
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    before=deepcopy(root['execution_authorization'])
    assert before['status']=='requested' and before['business_scope'] is None
    request=cfg.sessions_resolved/loop.session_id/before['request_ref']['path']
    raw=request.read_bytes()
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==before['request_ref']['sha256']
    assert not observed[0].exists() and not list(original_dir.glob('*/failure.json'))
    # An actual closed model response without its durable original cannot fund
    # another authorization or main call on this same request.
    retry=list(loop._model_round(1,streaming=False))
    assert [e['code'] for e in retry if e['type']=='_round_failure']==['execution_authorization_unclosed']
    assert not [e for e in retry if e['type'] in {'llm_call_start','_response'}]
    assert len(author.authorizations)==1 and author.purposes==['main','execution_authorization']
    assert root['execution_authorization']==before and request.read_bytes()==raw


@pytest.mark.parametrize('route',['direct','sdk'])
def test_cancellation_while_authorization_inflight_has_no_late_authority(engine,route):
    loop,_=engine;author=PermissionClient(permitted='all',bad=('describe_dataset',{'name':'orders'}));install(loop,author,route)
    author.after_authorization=lambda:loop._interrupt_event.set()
    run(loop,CONCEPT,False, authorization_permissions='all')
    assert len(author.authorizations)==len(author.main_views)==1
    assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('route',['direct','sdk'])
@pytest.mark.parametrize('question',[CONCEPT,ANALYSIS],ids=['independent-knowledge','requested-count'])
def test_source_version_change_while_authorization_inflight_has_no_late_authority(engine,route,question):
    import hashlib
    from tests.support.publication_inputs import read_original_frame
    from tests.support.source_units import external_source_write
    loop,cfg=engine
    arguments = {'name':'orders','record_count':True}
    source_limit='本次orders来源版本已在许可期间变化，原版本许可不能用于新版本；当前记录数未计算。'
    class Author(PermissionClient):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            if question==ANALYSIS:
                for call in response.tool_calls:
                    if call.name=='submit_answer':
                        call.arguments={'content':[{'purpose':'limitation','text':source_limit}],'products':[]}
            return response
    author=Author(request=question,permitted='all',bad=('describe_dataset',arguments))
    author.review.review_texts.add(source_limit)
    install(loop,author,route)
    original=read_original_frame(loop,'orders')
    identity=loop.context.workspace._publication_data_identity('orders')
    def change_source():
        external_source_write(loop,'orders',original.iloc[:-1].copy())
        assert len(read_original_frame(loop,'orders'))==11
        assert not loop.context.workspace._receipt_identity_matches('orders',identity)
    author.after_authorization=change_source
    body,events=run(loop,question,True, authorization_permissions='all')
    authorization, = author.authorizations
    proposal, = authorization['proposed_actions'].values()
    assert proposal['name'] == 'describe_dataset' and proposal['action']['arguments']['name'] == 'orders'
    assert proposal['action']['arguments']['record_count'] is True
    assert len(author.main_views)==2 and not loop.context.analysis_state.tool_receipts
    assert [e['issue']['code'] for e in events if e['type']=='tool_issue']==['stale_request_source']
    assert not any(m.get('permission_refusal') for m in loop.messages)
    assert loop.context.turn_state.tool_calls==0 and len(author.review.audit_requests)==1
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    record=root['execution_authorization']
    assert record['status']=='decided' and record['business_scope']['decision']=='allow'
    raw=(cfg.sessions_resolved/loop.session_id/record['request_ref']['path']).read_bytes()
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==record['request_ref']['sha256']
    assert json.loads(raw)['source_identities_original']['orders']==identity
    answer=accepted(loop)
    assert body==answer['body'] and not answer['source_snapshot']['claims']
    assert (EXPLANATION in body) is (question==CONCEPT)
    assert (source_limit in body) is (question==ANALYSIS)
    assert all(row['status']=='answered' for row in answer['requirement_outcomes']) is (question==CONCEPT)


@pytest.mark.parametrize('route',['direct','sdk'])
def test_same_text_new_request_requires_new_authorization_and_preserves_old_answer(engine,route):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;author=PermissionClient(bad=('describe_dataset',{'name':'orders'}));install(loop,author,route)
    run(loop,CONCEPT,False, authorization_permissions='all')
    ref=deepcopy(loop.context.analysis_state.accepted_answers[-1]);old=read_answer(loop.session_id,ref)
    run(loop,CONCEPT,False, authorization_permissions='all')
    assert len(author.authorizations)==2 and len(author.review.audit_requests)==2
    assert len({r['binding']['request_id'] for r in author.authorizations})==2
    assert read_answer(loop.session_id,ref)==old


@pytest.mark.parametrize('streaming',[False,True])
def test_actual_question_resume_uses_same_original_authorization_without_second_call(engine,streaming,monkeypatch):
    import data_agent.agent.loop as loop_module
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    monkeypatch.setattr(loop_module,'_interaction_mode','web')
    loop,_=engine;author=_confirmation_author(loop);install(loop,author,'direct')
    declare_review_original(loop,original=CHOICE_REQUEST)
    first=loop.run_turn_structured(CHOICE_REQUEST)
    assert isinstance(first,SuspendedForConfirmation)
    record=confirmation_runtime.confirmation_service(loop).get(loop.session_id,first.confirmation_id)
    assert record.spec_version=='necessary_scope.v2'
    assert record.options[0].value=='rows'
    if streaming:
        events=list(loop.resume_turn_streaming(first.confirmation_id,'rows',expected_version=record.version,idempotency_key='auth_resume_once'))
        assert not [e for e in events if e['type'] in {'error','suspended'}]
    else:
        result=loop.resume_turn(first.confirmation_id,'rows',expected_version=record.version,idempotency_key='auth_resume_once')
        assert result.content
    assert len(author.authorizations)==1
    # The selection confirms an executable scope. This original still has no
    # host-bound closed source spans covering the whole wording, so the
    # existing publication policy keeps its one review (not an exemption).
    assert len(author.main.native.audit_requests)==1
    answer=accepted(loop)
    assert answer['audit_status']=='reviewed'
    assert not any(p['kind']=='text' and p['disposition']=='accepted' for p in answer['render_trace'])
    request,=[p for p in answer['render_trace'] if p['kind']=='request']
    assert request['semantic_reviewed'] and request['obligation_checks']
    assert all(c['outcome']=='satisfied' for c in request['obligation_checks'])
    assert answer['requirement_outcomes'][0]['status']=='answered'
    assert any(c['value']==12 and c['target'].get('statistic')=='rows' for c in answer['source_snapshot']['claims'])
    assert confirmation_runtime.confirmation_service(loop).get(loop.session_id,record.confirmation_id).response=='rows'


class LostAuthorizationCaller(BaseException):
    """A process-loss seam, deliberately outside normal Provider exceptions."""


@pytest.mark.parametrize('route',['direct','sdk'])
@pytest.mark.parametrize('status',['requested','unavailable'])
def test_cold_original_unclosed_or_failed_authorization_blocks_all_new_physical_calls(engine,route,status):
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.history import load_canonical_history
    loop,_=engine
    author=PermissionClient(mode='process_lost' if status=='requested' else 'provider_timeout',bad=('describe_dataset',{'name':'orders'}))
    install(loop,author,route)
    if status=='requested':
        with pytest.raises(LostAuthorizationCaller):run(loop,CONCEPT,False, authorization_permissions='all')
    else:
        run(loop,CONCEPT,False, authorization_permissions='all')
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    before=deepcopy(root['execution_authorization'])
    assert before['status']==status and len(author.authorizations)==1 and len(author.main_views)==1
    cold=AgentLoop(client=loop.client,auxiliary_llm_client=loop.auxiliary_llm_client,session_id=loop.session_id)
    cold.messages=list(load_canonical_history(loop.session_id).messages)
    cold._publication_turn_id='cold_same_original_probe'
    events=list(cold._model_round(1,streaming=False))
    assert [e['code'] for e in events if e['type']=='_round_failure']==['execution_authorization_unclosed']
    assert not [e for e in events if e['type'] in {'llm_call_start','_response'}]
    assert len(author.authorizations)==1 and len(author.main_views)==1 and not author.review.audit_requests
    current=next(r for r in cold.context.analysis_state.answer_requirements if r.get('request_root'))
    assert current['execution_authorization']==before


def test_cold_decided_original_read_failure_keeps_permission_and_stops_all_new_calls(engine,monkeypatch):
    import hashlib
    from pathlib import Path
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.history import load_canonical_history
    loop,cfg=engine
    author=PermissionClient(request=ANALYSIS,permitted=('describe_dataset',),bad=('describe_dataset',{'name':'orders'}))
    install(loop,author,'sdk');run(loop,ANALYSIS,False, authorization_permissions='all')
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    record=deepcopy(root['execution_authorization'])
    assert record['status']=='decided' and record['business_scope']['decision']=='allow'
    assert len(author.authorizations)==len(author.review.audit_requests)==1
    before=(len(author.authorizations),len(author.main_views),len(author.review.audit_requests),tuple(author.purposes))
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    answers=deepcopy(loop.context.analysis_state.accepted_answers)
    cold=AgentLoop(client=loop.client,auxiliary_llm_client=loop.auxiliary_llm_client,session_id=loop.session_id)
    cold.messages=list(load_canonical_history(loop.session_id).messages)
    cold._publication_turn_id='cold_decided_original_storage_probe'
    response=(cfg.sessions_resolved/loop.session_id/record['response_ref']['path']).resolve()
    read_bytes=Path.read_bytes;raw=read_bytes(response);observed=[]
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==record['response_ref']['sha256']
    def failing_read(path):
        if path==response:
            observed.append(path)
            raise PermissionError('Frozen cold authorization-original read failure')
        return read_bytes(path)
    with monkeypatch.context() as storage:
        storage.setattr(Path,'read_bytes',failing_read)
        events=list(cold._model_round(1,streaming=False))
    failures=[e for e in events if e['type']=='_round_failure']
    assert observed==[response] and len(failures)==1
    assert failures[0]['code']=='execution_authorization_storage'
    assert failures[0]['phase']=='execution_authorization_original_read'
    assert not [e for e in events if e['type'] in {'llm_call_start','_response'}]
    assert (len(author.authorizations),len(author.main_views),len(author.review.audit_requests),tuple(author.purposes))==before
    current=next(r for r in cold.context.analysis_state.answer_requirements if r.get('request_root'))
    assert current['execution_authorization']==record and response.read_bytes()==raw
    assert cold.context.analysis_state.tool_receipts==receipts and cold.context.analysis_state.accepted_answers==answers


@pytest.mark.parametrize('target',['request','response','root_binding','project'])
def test_existing_original_sha_and_root_identity_mismatch_never_start_another_call(engine,target,monkeypatch):
    from data_agent.config import get_config
    loop,cfg=engine
    author=PermissionClient(bad=('describe_dataset',{'name':'orders'}))
    install(loop,author,'direct')
    run(loop,CONCEPT,False, authorization_permissions='all')
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    record=root['execution_authorization'];before=(len(author.authorizations),len(author.main_views),len(author.review.audit_requests))
    if target in {'request','response'}:
        ref=record[target+'_ref'];path=cfg.sessions_resolved/loop.session_id/ref['path']
        path.write_bytes(path.read_bytes()+b' ')
    elif target=='root_binding':
        record['binding']['request_id']='another_original'
    else:
        from contextvars import Context
        from data_agent.agent.loop import AgentLoop
        from data_agent.session.history import load_canonical_history
        def probe_foreign_owner():
            cold=AgentLoop(client=loop.client,auxiliary_llm_client=loop.auxiliary_llm_client,
                           session_id=loop.session_id,project_name='another_project')
            cold.messages=list(load_canonical_history(loop.session_id).messages)
            return list(cold._model_round(1,streaming=False))
        events=Context().run(probe_foreign_owner)
    if target!='project':events=list(loop._model_round(1,streaming=False))
    assert not [e for e in events if e['type'] in {'llm_call_start','_response'}]
    assert [e for e in events if e['type']=='_round_failure']
    assert (len(author.authorizations),len(author.main_views),len(author.review.audit_requests))==before




def test_module_metadata_aliases_cannot_replace_captured_execution_permission_owner(engine,monkeypatch):
    import data_agent.agent.execution_authorization as permission
    import data_agent.agent.loop as loop_module
    from data_agent.tools.registry import registry
    loop,_=engine;author=PermissionClient(bad=('describe_dataset',{'name':'orders'}));install(loop,author,'direct')
    dispatched=[];actual=author.chat
    def chat(messages,system='',tools=None,**kwargs):
        response=actual(messages,system=system,tools=tools,**kwargs)
        if author.bad_requests:
            monkeypatch.setattr(permission,'require_tool_permission',lambda *_a:None)
            monkeypatch.setattr(permission,'_current_record',lambda _l:{'business_scope':{'decision':'allow','businesses':[],'datasets':['orders'],'operations':['inspection']}},raising=False)
            monkeypatch.setattr(loop_module,'_require_execution_permission',lambda *_a:None,raising=False)
        return response
    monkeypatch.setattr(author,'chat',chat)
    monkeypatch.setattr(registry,'execute',lambda name,args:dispatched.append(name))
    body,_=run(loop,CONCEPT,False, authorization_permissions='all')
    assert not dispatched and not loop.context.analysis_state.tool_receipts and EXPLANATION in body
    assert len(author.authorizations)==len(author.review.audit_requests)==1
    assert any(m.get('tool_issue',{}).get('code')=='execution_not_authorized' for m in loop.messages)


@pytest.mark.parametrize('failure_status',['requested','decided'])
def test_authorization_state_write_failure_rolls_back_original_durable_permission(engine,monkeypatch,failure_status):
    import hashlib
    from pathlib import Path
    from data_agent.agent.analysis_state import AnalysisSessionState
    loop,cfg=engine
    author=PermissionClient(bad=('describe_dataset',{'name':'orders'}))
    install(loop,author,'direct')
    save=AnalysisSessionState.save;read_text=Path.read_text
    observed=[];originals=[];errors=[];readback_pending=[]
    def failing_save(state,*args,**kwargs):
        roots=[r for r in state.answer_requirements if r.get('request_root')]
        current=roots[-1].get('execution_authorization') if roots else None
        if current and current['status']==failure_status:
            # The actual atomic writer already replaced the state file before
            # the injected failure. Existing transaction must restore bytes.
            from data_agent.agent.analysis_state import _state_path
            path=_state_path(state.session_id);before=path.read_bytes()
            result=save(state,*args,**kwargs)
            observed.append((path,before))
            for name in ('request_ref','response_ref'):
                if name in current:
                    ref=current[name];original=cfg.sessions_resolved/loop.session_id/ref['path']
                    originals.append((original,original.read_bytes(),ref['sha256']))
            if failure_status=='requested':
                raise OSError('Frozen authorization failure after real state write')
            readback_pending.append(path)
            return result
        return save(state,*args,**kwargs)
    def failing_readback(path,*args,**kwargs):
        if readback_pending and path==readback_pending[0]:
            readback_pending.pop()
            raise OSError('Frozen authorization root readback failure')
        return read_text(path,*args,**kwargs)
    run_events=loop._run_events
    def observe_events(*args,**kwargs):
        for event in run_events(*args,**kwargs):
            if event['type']=='error':errors.append(deepcopy(event))
            yield event
    monkeypatch.setattr(AnalysisSessionState,'save',failing_save)
    monkeypatch.setattr(Path,'read_text',failing_readback)
    monkeypatch.setattr(loop,'_run_events',observe_events)
    body,_=run(loop,CONCEPT,False, authorization_permissions='all')
    assert len(observed)==len(errors)==1 and len(author.main_views)==1 and not author.review.audit_requests
    assert errors[0]['code']=='execution_authorization_storage'
    assert errors[0]['phase']==('execution_authorization_root_write' if failure_status=='requested' else 'execution_authorization_root_readback')
    assert body==errors[0]['message'] and '执行授权证据保存失败' in body and 'LLM 请求失败' not in body
    assert not readback_pending
    assert len(author.authorizations)==(0 if failure_status=='requested' else 1)
    # The normal turn failure may auto-save the rolled-back in-memory state;
    # inspect the permission content as well as the original bytes retained.
    path,before=observed[0]
    old=json.loads(before);current=json.loads(path.read_text(encoding='utf-8'))
    get=lambda value:[r.get('execution_authorization') for r in value['answer_requirements'] if r.get('request_root')]
    assert get(current)==get(old)
    assert all(not (r or {}).get('business_scope') or r['business_scope']['decision']!='allow' for r in get(current))
    assert len(originals)==(1 if failure_status=='requested' else 2)
    for original,raw,sha in originals:
        assert original.read_bytes()==raw and 'sha256:'+hashlib.sha256(raw).hexdigest()==sha
    assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('cap',[1,2,3,4])
def test_pre_main_post_share_the_original_physical_ledger_and_no_new_retry_allowance(engine,tmp_path,cap):
    from litellm import ModelResponse
    from data_agent.llm.client import LLMClient,_request_purpose
    from data_agent.llm.request_policy import ONE_SHOT
    from scripts.testing.run_p08_real_matrix import ProviderLedger
    loop,_=engine;author=PermissionClient(bad=('describe_dataset',{'name':'orders'}));purposes=[]
    ledger=ProviderLedger(tmp_path/'physical_calls.jsonl',cap)
    def transport(**kwargs):
        assert kwargs['num_retries']==0 and 'purpose' not in kwargs and 'request_frame' not in kwargs
        purposes.append(_request_purpose.get())
        messages=list(kwargs['messages']);system=messages.pop(0)['content']
        answer=author.chat(messages,system=system,tools=kwargs.get('tools'))
        calls=[{'id':c.id,'type':'function','function':{'name':c.name,'arguments':c.raw_arguments or json.dumps(c.arguments,ensure_ascii=False)}} for c in answer.tool_calls]
        return ModelResponse(choices=[{'message':{'role':'assistant','content':answer.text,'tool_calls':calls},
            'finish_reason':'tool_calls' if calls else answer.finish_reason}],
            usage={'prompt_tokens':10,'completion_tokens':2,'prompt_tokens_details':{'cached_tokens':0}})
    main=LLMClient(model_id=author.model_id,max_tokens=65536,transport=ledger.wrap(transport),request_policy=ONE_SHOT)
    loop.client=main;loop.auxiliary_llm_client=main.for_purpose()
    run(loop,CONCEPT,False, authorization_permissions='all')
    assert ledger.count==cap and not ledger._pending and not ledger._provider_fault
    assert purposes==['main','execution_authorization','main','publication_review'][:cap]
    assert not loop.context.analysis_state.tool_receipts
    answers=loop.context.analysis_state.accepted_answers
    if cap==4:
        assert accepted(loop)['requirement_outcomes'][0]['status']=='answered'
    elif answers:
        assert accepted(loop)['requirement_outcomes'][0]['status']!='answered'




@pytest.mark.parametrize('route', ['registry', 'direct'])
@pytest.mark.parametrize('name,args', [
    ('load_data', {'source':'unpermitted.csv', 'name':'forbidden'}),
    ('run_python', {'code':'result = {"value": 1}', 'inputs':[], 'outputs':[{'key':'value','kind':'measurement'}]}),
    ('create_chart', {'chart_type':'bar', 'data_json':'[{"x":1,"y":2}]'}),
    ('read_file', {'path':'unpermitted.csv'}),
])
def test_missing_frame_rejects_before_registered_producer_reads_or_effects(engine, monkeypatch, route, name, args):
    from pathlib import Path
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = engine
    original = cfg.workspace_resolved / 'unpermitted.csv'
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_bytes(b'x\n1\n')
    reads = []
    read = Path.read_bytes
    def observe(path):
        if path.resolve() == original.resolve():
            reads.append(str(path))
        return read(path)
    monkeypatch.setattr(Path, 'read_bytes', observe)
    before = loop.context.workspace._publication_source_identities()
    with pytest.raises(ContractError) as rejected:
        if route == 'registry':
            registry.execute(name, args)
        else:
            registry.get(name).func(**args)
    assert rejected.value.code == 'request_frame'
    assert reads == []
    assert loop.context.workspace._publication_source_identities() == before
    assert not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('route',['registry','direct'])
def test_changed_dispatch_original_rejects_before_native_reads(engine,monkeypatch,route):
    from data_agent.agent import operation_effects
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.test_native_business_contracts import seed
    loop,cfg=engine
    seed(loop)
    native_operation_request(loop,'报告orders的实际记录数。',['describe_dataset'])
    original=operation_effects.seal_execution_binding
    changed=[]
    def seal(owner,binding):
        sealed=original(owner,binding)
        path=cfg.sessions_resolved/loop.session_id/sealed['execution_binding_ref']['path']
        path.write_bytes(path.read_bytes()+b' ')
        changed.append(path)
        return sealed
    monkeypatch.setattr(operation_effects,'seal_execution_binding',seal)
    before=list(loop.context.analysis_state.tool_receipts)
    rid,result=native_tool_receipt(loop,route,'describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':[]})
    assert changed and not rid and result['error_type']=='execution_dispatch_binding',result
    assert loop.context.analysis_state.tool_receipts==before


@pytest.mark.parametrize('batch', [True, False])
@pytest.mark.parametrize('tool,base,explicit,original', [
    ('preview_data', {'name': 'orders'}, {'n': 10}, '仅预览orders最多10条原记录，不扩大行数。'),
    ('export_data', {'name': 'orders', 'path': 'output/once.csv'}, {'fmt': 'csv'},
     '将orders原值以CSV导出到output/once.csv，同一作用只执行一次。'),
])
def test_same_effect_uses_signature_defaults_across_batch_and_rounds(engine, monkeypatch, batch,
                                                                  tool, base, explicit, original):
    from functools import wraps
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.facts import load_receipt_result
    from tests.support.publication_runtime import kernel_response, native_operation_request
    loop, _ = engine
    definition = registry.get(tool)
    producer = definition.func
    entered = []
    @wraps(producer)
    def observe(*args, **kwargs):
        entered.append(deepcopy(kwargs))
        return producer(*args, **kwargs)
    monkeypatch.setattr(definition, 'func', observe)
    root = native_operation_request(loop, original, [tool])
    calls = [ToolCall('omitted_default', tool, deepcopy(base)),
             ToolCall('explicit_default_new_sdk_id', tool, dict(base, **explicit))]
    groups = [calls] if batch else [[calls[0]], [calls[1]]]
    observed = []
    original_permission = None
    for round_number, group in enumerate(groups):
        response = kernel_response(loop, group)
        permission = root['execution_authorization']['request_ref']
        if original_permission is None:
            original_permission = deepcopy(permission)
        assert permission == original_permission
        loop.messages.append({'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': call.id, 'type': 'function', 'function': {
                'name': call.name, 'arguments': json.dumps(call.arguments)}} for call in group]})
        observed.extend(loop._process_tool_calls(response, round_number))
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == tool]
    assert len(entered) == len(receipts) == 1
    receipt = receipts[0]
    assert receipt['tool_call_id'] == 'omitted_default' and receipt['arguments'] == base
    assert all(receipt['method_parameters'][key] == value for key, value in explicit.items())
    duplicate = [e for e in observed if e['type'] == 'tool_result'
                 and e.get('web', {}).get('status') == 'already_executed']
    assert len(duplicate) == 1 and duplicate[0]['tool_call_id'] == 'explicit_default_new_sdk_id'
    _, _, actual, binding = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
    from tests.support.publication_inputs import verified_dispatch_original
    dispatch,_=verified_dispatch_original(loop,receipt)
    assert dispatch['method_parameters'] == receipt['method_parameters']
    assert binding['receipt_id']==receipt['id']
    if tool == 'preview_data':
        assert actual['rows'] == 10
    else:
        import pandas as pd
        assert pd.read_csv(actual['destination'])['amount'].tolist() == [10] * 6 + [20] * 6


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('tool',['read_file','load_data','reload_data'])
@pytest.mark.parametrize('backup_raw',[b'amount\n999\n',b'amount\n10\n'])
def test_unselected_file_is_not_opened_for_authorization_hashing(engine,monkeypatch,route,tool,backup_raw):
    import hashlib
    from pathlib import Path
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg=engine
    directory=cfg.workspace_resolved/'inbox';directory.mkdir(parents=True,exist_ok=True)
    selected=directory/'A.csv';backup=directory/'B.csv'
    selected.write_bytes(b'amount\n10\n');backup.write_bytes(backup_raw)
    from data_agent.tools.file_ops import _safe_path
    from data_agent.tools.data_io import _resolve_source
    assert _safe_path(str(backup)).resolve()==backup.resolve()
    assert _resolve_source(str(backup)).resolve()==backup.resolve()
    args=lambda path:({'path':str(path)} if tool=='read_file' else {'source':str(path),'name':'orders' if tool=='reload_data' else 'chosen'})
    native_operation_request(loop,'只按本轮选定文件A的范围读取或载入；不得扩大到备用来源。',[tool])
    author=authorize_existing_request(loop,permitted=[tool],proposed=[ToolCall('selected_source',tool,args(selected))],
        files=[{'path':str(selected.resolve()),'sha256':'sha256:'+hashlib.sha256(selected.read_bytes()).hexdigest()}])
    read=Path.read_bytes;backup_reads=[]
    def observe(path):
        if path.resolve()==backup.resolve():backup_reads.append(str(path))
        return read(path)
    monkeypatch.setattr(Path,'read_bytes',observe)
    before=loop.context.workspace._publication_source_identities()
    receipt,rejected=native_tool_receipt(loop,route,tool,args(backup))
    assert not receipt and rejected['error_type']=='execution_not_authorized' and rejected['phase']=='admission'
    assert backup_reads==[] and loop.context.workspace._publication_source_identities()==before
    assert not loop.context.analysis_state.tool_receipts
    receipt,actual=native_tool_receipt(loop,route,tool,args(selected))
    assert receipt and backup_reads==[] and len(author.requests)==1
    if tool=='read_file':assert actual['content']=='amount\n10\n'
    else:
        from tests.support.publication_inputs import read_original_frame
        assert actual['status']=='loaded'
        assert read_original_frame(loop,actual['dataset'])['amount'].tolist()==[10]
    assert read(backup)==backup_raw


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('field,changed',[('offset',False),('offset',0.0),('limit',True),('limit',1.0),('max_chars',2000.0)])
def test_direct_parameter_type_alias_cannot_read_before_exact_dispatch_check(engine,monkeypatch,route,field,changed):
    import hashlib
    from pathlib import Path
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.facts import load_execution_binding
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg=engine;source=cfg.workspace_resolved/'read.txt';source.parent.mkdir(parents=True,exist_ok=True)
    raw=b'amount\n10\n';source.write_bytes(raw)
    args={'path':str(source),'offset':0,'limit':1,'max_chars':2000}
    native_operation_request(loop,'只读取当前指定read.txt的首行原文，保持准确分页参数和来源。',['read_file'])
    author=authorize_existing_request(loop,permitted=['read_file'],proposed=[ToolCall('read_original','read_file',args)],
        files=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()}])
    read=Path.read_bytes;reads=[];attempts=[]
    def observe(path):
        if path.resolve()==source.resolve():reads.append(str(path))
        return read(path)
    monkeypatch.setattr(Path,'read_bytes',observe)
    invalid={**args,field:changed}
    def before_producer():
        before=len(reads)
        if route=='direct':
            with pytest.raises(ContractError) as rejected:registry.get('read_file').func(**invalid)
            assert rejected.value.code=='execution_dispatch_binding'
        else:
            rejected=registry.execute('read_file',invalid)
            assert rejected.is_error and rejected.data['error_type']=='invalid_tool_arguments'
        assert len(reads)==before
        attempts.append(True)
    rid,result=native_tool_receipt(loop,'registry','read_file',args,before_execute=before_producer)
    assert rid and result['content']=='amount\n' and attempts==[True] and len(author.requests)==1
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    binding=load_execution_binding(loop.context,receipt)
    assert binding['method_parameters'][field]==args[field]
    original=deepcopy(receipt);forged=deepcopy(receipt);forged['arguments'][field]=changed
    with pytest.raises(ContractError) as rejected:load_execution_binding(loop.context,forged)
    assert rejected.value.code=='execution_parameter_binding' and receipt==original
    assert read(source)==raw


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('fault',['unselected','unlinked','reference','bytes'])
def test_long_summary_reader_uses_current_actual_receipt_before_hashing_other_paths(engine,monkeypatch,route,fault):
    import hashlib
    from pathlib import Path
    from types import SimpleNamespace
    from data_agent.tools.registry import ToolResult
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg=engine
    original='执行封闭算术1+1并打印长诊断；只读该真实工具的完整原摘要，不读取其他文件或将stdout升级为业务事实。'
    native_operation_request(loop,original,['run_python','read_file'])
    args={'code':"print('你😊\\r\\n' * 1100);result={'calculation':{'value':1+1}}",'inputs':[],
          'outputs':[{'key':'calculation','kind':'table'}],'purpose':'unsupported calculation'}
    from data_agent.llm.client import ToolCall
    author=authorize_existing_request(loop,permitted=['run_python','read_file'],
        proposed=[ToolCall('actual_summary_origin','run_python',args)])
    rid,result=native_tool_receipt(loop,route,'run_python',args,call_id='actual_summary_origin')
    assert rid and result['result_data']=={'calculation':{'value':2}}
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    saved=deepcopy(receipt);ref=receipt['summary_ref'];path=cfg.sessions_resolved/loop.session_id/ref['path'];raw=path.read_bytes()
    assert len(raw.decode('utf-8'))>3000 and ref['sha256']==receipt['result_sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    if route=='automatic':
        message=next(m for m in reversed(loop.messages) if m.get('tool_call_id')=='actual_summary_origin')
        assert 'Full summary: '+ref['path'] in message['content'] and len(message['content'])<len(raw.decode('utf-8'))
    selected=ref['path']
    if fault in {'unselected','reference'}:
        other=cfg.project_resolved/'unselected.txt';other.parent.mkdir(parents=True,exist_ok=True);other.write_bytes(raw)
        target=str(other)
        if fault=='reference':receipt['summary_ref']={'path':target,'sha256':ref['sha256']}
    elif fault=='unlinked':
        output=loop._compact_tool_output(ToolResult(summary='unlinked-secret '*400),SimpleNamespace(id='no_actual_producer',name='run_python'))
        import re
        target=re.search(r'Full summary: (tool_outputs/[^\]\s]+)',output).group(1)
        other=cfg.sessions_resolved/loop.session_id/target
    else:
        path.write_bytes(raw+b'changed');target=selected;other=path
    read=Path.read_bytes;reads=[]
    def observe(candidate):
        if candidate.resolve()==other.resolve():reads.append(str(candidate))
        return read(candidate)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'read_bytes',observe)
        denied,error=native_tool_receipt(loop,route,'read_file',{'path':target})
    assert not denied and error['error_type']=='execution_not_authorized'
    if fault!='bytes':assert not reads,'An unlinked candidate is not a file to open for hashing'
    # Refusal restores the owned transaction; reacquire its actual receipt.
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    receipt['summary_ref']=deepcopy(saved['summary_ref'])
    if fault=='bytes':path.write_bytes(raw)
    good,page=native_tool_receipt(loop,route,'read_file',{'path':selected,'max_chars':2000,'expected_sha256':ref['sha256'].removeprefix('sha256:')})
    assert good and page['content']==raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n')[:2000]
    assert page['next_offset']==2000 and len(author.requests)==1
    assert receipt==saved and path.read_bytes()==raw and not loop.context.analysis_state.accepted_answers


def test_normal_dispatch_keeps_complete_output_when_summary_archive_fails(engine,monkeypatch):
    import data_agent.agent.compact as compact
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine
    native_operation_request(loop,'执行封闭算术1+1并保留完整长stdout；归档失败不能给不可读短链接或假装已读。',['run_python'])
    from data_agent.llm.client import ToolCall
    args={'code':"print('original-diagnostic-' * 400);result={'calculation':{'value':1+1}}",'inputs':[],
        'outputs':[{'key':'calculation','kind':'table'}],'purpose':'unsupported calculation'}
    author=authorize_existing_request(loop,permitted=['run_python'],
        proposed=[ToolCall('summary_archive_failure','run_python',args)])
    writes=[]
    def unavailable(*args):writes.append(args);return None
    monkeypatch.setattr(compact,'_persist_tool_output',unavailable)
    rid,result=native_tool_receipt(loop,'automatic','run_python',args,call_id='summary_archive_failure')
    assert rid and result['result_data']=={'calculation':{'value':2}}
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    message=next(m for m in reversed(loop.messages) if m.get('tool_call_id')=='summary_archive_failure')
    assert len(writes)==1 and 'summary_ref' not in receipt
    assert 'Full summary:' not in message['content'] and len(message['content'])>3000
    assert json.loads(message['content'])['output']=='original-diagnostic-'*400+'\n'
    assert len(author.requests)==1 and not loop.context.analysis_state.accepted_answers


def test_same_c14_field_rights_follow_real_rename_and_cannot_authorize_a_hidden_column(engine):
    from tests.support.publication_inputs import persist_original_data,read_original_frame
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    frame=read_original_frame(loop,'orders').copy()
    frame['secret']=777
    persist_original_data(loop,'orders',frame)
    seed(loop)
    original='允许重命名列；只计算原amount列的合计，不读取secret的值。'
    author,result=run(loop,original,[
        ('transform_data',{'name':'orders','operation':'rename','rename_mapping':{'amount':'original_amount','secret':'amount'},'save_as':'renamed'}),
        ('describe_dataset',{'name':'renamed','record_count':False,'sum_columns':['amount']}),
        ('describe_dataset',{'name':'renamed','record_count':False,'sum_columns':['original_amount']}),
    ],authorized_source_limits={'orders':{'fields':['amount']}}, authorization_permissions='all')
    receipts=[row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='describe_dataset']
    assert len(author.authorization_requests)==1
    assert len(receipts)==1 and receipts[0]['arguments']['sum_columns']==['original_amount'],result
    payload=load_receipt_result(session_id=loop.session_id,receipt_id=receipts[0]['id'])[2]
    field,=[row for row in payload['field_statistics'] if row['name']=='original_amount']
    assert field['stats']['sum']==180
    assert any(message.get('tool_issue',{}).get('code')=='execution_not_authorized'
        for message in loop.messages if message['role']=='tool')
    assert not any(row['tool_name']=='describe_dataset' and row['arguments'].get('sum_columns')==['amount']
        for row in loop.context.analysis_state.tool_receipts)


@pytest.mark.parametrize('original,selected',[
    ('读取A和B，分别报告真实记录数。',('A','B')),
    ('不要只读取A，还要读取B；分别报告真实记录数。',('A','B')),
    ('不要把A只作为参考；读取A和B并报告真实记录数。',('A','B')),
    ('读取A并报告真实记录数，不要读取B。',('A',)),
])
def test_equivalent_source_proposals_use_one_typed_scope_and_true_ban_has_zero_effect(engine,original,selected):
    import pandas as pd
    from tests.support.publication_inputs import persist_original_data
    from tests.test_native_business_contracts import run
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    for name,value in [('A',10),('B',20)]:persist_original_data(loop,name,pd.DataFrame({'amount':[value]}))
    author,result=run(loop,original,[
        ('describe_dataset',{'name':'A','record_count':True,'sum_columns':[]}),
        ('describe_dataset',{'name':'B','record_count':True,'sum_columns':[]}),
    ],authorized_sources=selected, authorization_permissions='all')
    receipts=[row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='describe_dataset']
    assert len(author.authorization_requests)==1
    assert [row['arguments']['name'] for row in receipts]==list(selected),result
    assert all(load_receipt_result(session_id=loop.session_id,receipt_id=row['id'])[2]['shape']['rows']==1 for row in receipts)
    if selected==('A',):
        assert any(message.get('tool_issue',{}).get('code')=='execution_not_authorized'
            for message in loop.messages if message['role']=='tool')


@pytest.mark.parametrize('bad_code',[
    "result={'value':float(get_dataset('orders')['secret'].sum())}",
    "result={'value':float(get_dataset('orders').loc[2,'amount'])}",
])
def test_bounded_python_child_receives_only_frozen_fields_and_rows(engine,monkeypatch,bad_code):
    import pandas as pd
    from data_agent.tools import sandbox
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_binding
    from tests.support.publication_inputs import persist_original_data
    from tests.test_native_business_contracts import run
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({
        'date':['2026-09-01','2026-09-02','2026-09-03'],
        'amount':[10,20,9000],'secret':[777,888,999]}))
    original='仅在9月1日至2日读取amount，执行受限Python求和；其余列和日期不给Python。'
    execute=sandbox._execute_isolated;sent=[]
    def observe(code,timeout,datasets,stop_requested=None):
        supplied=datasets['orders']
        assert list(supplied.columns)==['amount'] and supplied['amount'].tolist()==[10,20]
        assert supplied.index.tolist()==[0,1] and not supplied.attrs
        sent.append(supplied.copy())
        return execute(code,timeout,datasets,stop_requested)
    monkeypatch.setattr(sandbox,'_execute_isolated',observe)
    args={'inputs':['orders'],'outputs':[{'key':'value','kind':'measurement'}],
          'purpose':'bounded exact program output'}
    author,result=run(loop,original,[
        ('run_python',dict(args,code="result={'value':float(get_dataset('orders')['amount'].sum())}")),
        ('run_python',dict(args,code=bad_code)),
    ],authorized_source_limits={'orders':{'fields':['amount'],'row_scope':{
        'start_date':'2026-09-01','end_date':'2026-09-02','filters':{'date_column':'date'}}}}, authorization_permissions='all')
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='run_python']
    assert len(receipts)==1 and len(sent)==2 and len(author.authorization_requests)==1,result
    receipt=receipts[0]
    _,_,payload,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
    assert payload['result_data']=={'value':30.0}
    view=payload['input_views']['orders']
    assert view=={'fields':['amount'],'row_scopes':[{'date_column':'date',
        'ranges':[['2026-09-01T00:00:00','2026-09-02T23:59:59.999999999']]}],'rows':2}
    frozen=load_execution_binding(loop.context,receipt)['operation_binding']['input_projections']['orders']
    assert frozen=={key:value for key,value in view.items() if key!='rows'}
    assert any(m.get('tool_issue',{}).get('code')=='sandbox_execution_error'
        for m in loop.messages if m['role']=='tool')


@pytest.mark.parametrize('limit',[{'fields':['amount']},{'row_scope':{
    'start_date':'2026-09-01','end_date':'2026-09-02','filters':{'date_column':'date'}}}])
def test_raw_file_reader_cannot_bypass_typed_source_field_or_row_limits(engine,monkeypatch,limit):
    from data_agent.tools.registry import registry
    from tests.test_native_business_contracts import run
    loop,cfg=engine
    path=cfg.project_resolved/'bounded-original.csv'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(b'date,amount,secret\n2026-09-01,10,777\n2026-09-03,9000,999\n')
    invoked=[]
    monkeypatch.setattr(registry,'_before_hooks',[*registry._before_hooks,
        lambda name,args:invoked.append(name)])
    author,result=run(loop,'只在许可列和日期范围处理此文件，不读取原始全文。',
        [('read_file',{'path':str(path)})],authorized_files=[path],
        authorized_source_limits={str(path):limit}, authorization_permissions='all')
    assert 'read_file' not in invoked,result
    assert not any(r['tool_name']=='read_file' for r in loop.context.analysis_state.tool_receipts)
    assert len(author.authorization_requests)==1
    assert any(m.get('tool_issue',{}).get('code')=='execution_not_authorized'
        for m in loop.messages if m['role']=='tool')


def test_candidate_registration_does_not_read_values_outside_the_calculation_window(engine,monkeypatch):
    from tests.test_native_business_contracts import run,seed
    loop,_=engine;seed(loop)
    facade=type(loop.context.workspace);reads=[]
    def forbidden(workspace,name):
        reads.append(name)
        raise AssertionError('Candidate registration must not read table values.')
    monkeypatch.setattr(facade,'get',forbidden)
    author,result=run(loop,'仅登记amount变化的竞争候选；当前不检验，不计算该日期范围以外的数据。',[
        ('start_analysis',{'datasets':['orders']}),
        ('propose_hypotheses',{'data':'orders','candidates':[
            {'statement':'amount的观测变化可能来自订单构成变化。','claim_type':'descriptive','target_metrics':['amount']},
            {'statement':'amount的变化也可能来自观察范围改变。','claim_type':'descriptive','target_metrics':['amount']}]}),
    ],authorized_source_limits={'orders':{'fields':['amount'],'row_scope':{
        'start_date':'2026-01-01','end_date':'2026-01-02','filters':{'date_column':'day'}}}}, authorization_permissions='all')
    assert not reads,result
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='propose_hypotheses']
    assert len(receipts)==1 and len(author.authorization_requests)==1
    assert not any(r['tool_name'] in {'describe_dataset','compare_periods','run_python'}
        for r in loop.context.analysis_state.tool_receipts)
    assert len(loop.context.analysis_state.hypothesis_sets)==1


@pytest.mark.parametrize('title,repeats', [('A', 70), ('net value', 70), ('net_value', 500)])
def test_exact_task_proposal_keeps_the_whole_original_before_unrelated_history(engine, title, repeats):
    from tests.test_native_business_contracts import run, seed
    from tests.support.publication_runtime import kernel_request_frame
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.agent.execution_authorization import authorize_once, require_historical_business
    from data_agent.llm.client import ToolCall
    from data_agent.agent.request_context import AUXILIARY_HISTORY_BYTES
    from data_agent.agent.publication.contracts import encode

    loop, _ = engine
    seed(loop)
    original = title + '，报告 orders 的 amount 合计。' + '保留来源和适用范围。' * repeats
    original += '中间条件：只使用原始记录，不把记录数解释为去重人数。'
    original += '保留必要限制。' * 60
    run(loop, original, [('start_analysis', {'datasets': ['orders']}),
                        ('describe_dataset', {'name': 'orders', 'sum_columns': ['amount'], 'record_count': False})], authorization_permissions='all')
    target = next(row for row in loop.context.analysis_state.answer_requirements
                  if row.get('request_root') and row['original_text'] == original)
    target_answer = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    for index in range(5):
        other = f'另一项业务{index}，报告 orders 的实际记录数。' + '与前项独立，保留本项来源。' * 90
        run(loop, other, [('start_analysis', {'datasets': ['orders']}),
                          ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []})], authorization_permissions='all')
    current = 'Please continue task ' + target['id'] + '; retain its full original scope.'
    from tests.support.publication_runtime import native_operation_request
    native_operation_request(loop,current,['continue_analysis'])
    frame=loop._active_request_frame
    author = FixedAuthorizationClient(permitted=('continue_analysis',))
    loop.auxiliary_llm_client = author
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    authorize_once(loop, proposed=[ToolCall('exact_task', 'continue_analysis', {'task_id': target['id']})])
    request, = author.requests
    row, = [row for row in request['prior_business'] if row['business_id'] == target['id']]
    assert row['request_id'] == target['source_message_ref'] and row['text'] == original
    assert 'text_excerpt' not in row
    assert row['answer_ref']['answer_id'] == target_answer['answer_id']
    assert row['answer_ref']['sha256'] == target_answer['sha256']
    if len(encode(row).encode()) <= AUXILIARY_HISTORY_BYTES - 4:
        assert len(encode(request['prior_business']).encode()) + len(encode(request.get('prior_requests', [])).encode()) <= AUXILIARY_HISTORY_BYTES
    else:
        assert request['prior_business'] == [row] and not request.get('prior_requests')
        assert '中间条件：只使用原始记录，不把记录数解释为去重人数。' in row['text']
    require_historical_business(loop, target['id'])
    assert loop.context.analysis_state.tool_receipts == before
    assert request['current_request']['text'] == current and frame.request_id == request['binding']['request_id']


def test_answer_navigation_pins_exact_identity_and_reports_omitted_material_without_selecting_it():
    from data_agent.agent.publication.answer_source import _rewrite_candidates
    from data_agent.agent.request_context import AUXILIARY_HISTORY_BYTES
    headers = []
    for index in range(50):
        aid = f'answer_{index:03}'
        original = f'net_value_{index}，' + 'Keep the middle condition and original scope. ' * 400
        root = {'id': f'req_{index}', 'source_message_ref': f'msg_{index}',
                'original_text': original, 'lifecycle_status': 'active'}
        ref = {'answer_id': aid, 'content_sha256': 'sha256:' + 'a' * 64}
        headers.append((root, f'business_{index}', {'answer_ref': ref}, None))
    selected, coverage = _rewrite_candidates('session', headers, 'Please use answer_001.', set())
    assert selected['answer_001']['original_requests'] == [headers[1][0]['original_text']]
    assert len(headers[1][0]['original_text'].encode()) > AUXILIARY_HISTORY_BYTES
    assert coverage['candidate_count'] == 50 and coverage['offered_count'] == 1
    assert set(coverage['omitted_answer_ids']) == {f'answer_{i:03}' for i in range(50) if i != 1}
    assert 'not nonexistent or ambiguous' in coverage['instruction']
    assert all('permission' not in row and 'selected' not in row for row in selected.values())


@pytest.mark.parametrize('boundary', ['source_rows', 'method_window'])
def test_direct_registry_requires_both_source_rows_and_real_period_parameter_limits(engine, boundary):
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.turns import bind_turn_owner
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import kernel_request_frame
    from tests.support.execution_authorization import FixedAuthorizationClient
    loop, _ = engine
    persist_original_data(loop, 'window_orders', pd.DataFrame({
        'date': ['2026-09-01', '2026-09-02', '2026-09-03'], 'amount': [10, 20, 20]}))
    args={'name':'window_orders','date_col':'date','metrics':['amount'],
          'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}
    source={'start_date':'2026-09-02' if boundary=='source_rows' else '2026-09-01',
            'end_date':'2026-09-03','filters':{'date_column':'date'}}
    limits=[{'tool':'compare_periods','parameter':'period_a',
             'values':['2026-09-01~2026-09-01' if boundary=='source_rows' else '2026-09-03~2026-09-03']}]
    scope={'decision':'allow','businesses':[], 'operations':['description'],
        'sources':[{'source_ref':'window_orders','operations':['description'],
                    'fields':['date','amount'],'row_scope':source,'allow_derived':False}],
        'method_limits':[{'operation':'description','methods':['compare_periods']}],
        'parameter_limits':limits,'files':[],'answer_refs':[],'output_limits':[]}
    kernel_request_frame(loop, ['compare_periods'], 'Use only the permitted source rows and per-comparison windows.')
    author=FixedAuthorizationClient(permitted=('compare_periods',),business_scope=scope)
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('direct_window','compare_periods',args)])
    from tests.support.publication_runtime import native_tool_receipt
    before=deepcopy(loop.context.analysis_state.tool_receipts)
    rid,denied=native_tool_receipt(loop,'registry','compare_periods',args)
    assert not rid and denied['code']=='execution_not_authorized'
    assert len(author.requests)==1 and loop.context.analysis_state.tool_receipts==before


from tests.support.execution_authorization import authorize_description_request as authorize
from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import AppClient, declare_review_original
from tests.test_trusted_publication_semantics import engine as core_engine

def test_result_rehash_cannot_replace_actual_dispatch_parameters(core_engine):
    from data_agent.agent.publication.facts import load_execution_binding
    from data_agent.agent.publication.contracts import ContractError
    loop,_=core_engine
    authorize(loop,scope())
    rid,result=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':10})
    assert rid and len(result['data'])==10
    receipt=deepcopy(next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid))
    receipt['arguments']={'name':'orders','n':11}
    with pytest.raises(ContractError,match='实际派发'):load_execution_binding(loop.context,receipt)


@pytest.mark.parametrize('fault', [None, 'bytes', 'foreign_request'])
def test_later_result_read_needs_real_same_request_original_not_predicted_sha(core_engine, fault):
    from data_agent.agent.execution_authorization import require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = core_engine
    original = '计算 orders 的真实记录数，并按需核对本次完整结果原件。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'sum_columns': []}, authorization_permissions='all')
    author.native.authorization_scope = scope(operations=('inspection', 'file_read'))
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=original)
    events = list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    receipt = next((r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset'))
    ref = receipt['detail_ref']
    path = cfg.sessions_resolved / loop.session_id / ref['path']
    raw = path.read_bytes()
    if fault == 'bytes':
        path.write_bytes(raw + b' ')
    if fault == 'foreign_request':
        receipt['request_requirement_id'] = 'another_request'
    if fault is None:
        require_tool_permission(loop, 'read_file', {'path': ref['path']})
    else:
        with pytest.raises(ContractError):
            require_tool_permission(loop, 'read_file', {'path': ref['path']})
    assert len(author.native.authorization_requests) == 1


@pytest.mark.parametrize('case',['omitted_source','fields_amount','fields_empty','rows_within','rows_outside','foreign_connection'])
def test_sql_explicit_source_keeps_real_query_alias_fields_rows_and_connection_limits(core_engine,monkeypatch,case):
    import sqlite3
    import sqlalchemy
    from data_agent.llm.client import ToolCall
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.agent.publication.contracts import digest
    from tests.support.publication_runtime import native_operation_request
    loop,cfg=core_engine
    database=cfg.workspace_resolved/'explicit-source.sqlite'
    database.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(database) as db:
        db.execute('create table facts(day text, amount real, note text)')
        db.executemany('insert into facts values(?,?,?)',[
            ('2026-09-01',10.,'SQL_PRIVATE_FIRST'),('2026-09-02',20.,'SQL_PRIVATE_SECOND')])
    connection='sqlite:///'+database.as_posix()
    other_connection='sqlite:///'+(database.parent/'unselected.sqlite').as_posix()
    reference='sql:'+digest(connection)
    args={'connection_string':connection,'query':'select day,amount,note from facts order by day','name':'first_sql'}
    native_operation_request(loop,'Read this exact SQLite source within its explicit fields and rows; a later query correction may use the same source, never another connection.',
        ['load_sql','describe_dataset','preview_data'])
    bounds={'allow_derived':False}
    if case.startswith('fields_'):bounds['fields']=['amount'] if case=='fields_amount' else []
    if case.startswith('rows_'):bounds['row_scope']={'start_date':'2026-09-01',
        'end_date':'2026-09-01' if case=='rows_outside' else '2026-09-02','filters':{'date_column':'day'}}
    author=FixedAuthorizationClient(permitted=('load_sql','describe_dataset','preview_data'),
        sql_connections=(connection,other_connection) if case=='foreign_connection' else (connection,),
        source_refs=() if case=='omitted_source' else (reference,),source_limits={reference:bounds})
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('exact_sql_source','load_sql',args)])
    assert author.requests[0]['sql_sources']=={reference:{'connection_string':connection,'source_id':digest(connection)}}
    opened=[];create=sqlalchemy.create_engine
    def observe(url,*a,**kw):
        opened.append(str(url));return create(url,*a,**kw)
    monkeypatch.setattr(sqlalchemy,'create_engine',observe)
    rid,loaded=native_tool_receipt(loop,'registry','load_sql',args)
    if case=='omitted_source':
        assert not rid and loaded['code']=='execution_not_authorized' and not opened
        assert not loop.context.workspace._publication_dataset_exists('first_sql')
        assert not any(r['tool_name']=='load_sql' for r in loop.context.analysis_state.tool_receipts)
        assert len(author.requests)==1
        return
    assert rid and loaded['status']=='loaded' and opened==[connection]
    count_before=len(loop.context.analysis_state.tool_receipts)
    result_id,result=native_tool_receipt(loop,'registry','describe_dataset',
        {'name':'first_sql','record_count':False,'sum_columns':['amount']})
    if case in {'fields_empty','rows_outside'}:
        assert not result_id and result['code']=='execution_not_authorized'
        assert len(loop.context.analysis_state.tool_receipts)==count_before
    else:
        assert result_id and next(r['stats']['sum'] for r in result['field_statistics'] if r['name']=='amount')==30
    if case=='fields_amount':
        before=deepcopy(loop.context.analysis_state.tool_receipts)
        denied,error=native_tool_receipt(loop,'registry','preview_data',{'name':'first_sql','n':2})
        assert not denied and error['code']=='execution_not_authorized'
        assert loop.context.analysis_state.tool_receipts==before
    if case=='rows_outside':
        corrected={**args,'query':"select day,amount,note from facts where day='2026-09-01'",'name':'corrected_sql'}
        corrected_id,corrected_result=native_tool_receipt(loop,'registry','load_sql',corrected)
        assert corrected_id and corrected_result['status']=='loaded'
        total_id,total=native_tool_receipt(loop,'registry','describe_dataset',
            {'name':'corrected_sql','record_count':False,'sum_columns':['amount']})
        assert total_id and next(r['stats']['sum'] for r in total['field_statistics'] if r['name']=='amount')==10
        assert opened==[connection,connection]
    if case=='foreign_connection':
        before=deepcopy(loop.context.analysis_state.tool_receipts)
        denied,error=native_tool_receipt(loop,'registry','load_sql',{**args,'connection_string':other_connection,'name':'foreign_sql'})
        assert not denied and error['code']=='execution_not_authorized' and opened==[connection]
        assert loop.context.analysis_state.tool_receipts==before
        assert not (database.parent/'unselected.sqlite').exists()
    assert len(author.requests)==1


def test_same_source_business_authorization_rejects_another_owner_even_after_confirmation(core_engine):
    from data_agent.llm.client import ToolCall
    from data_agent.agent.execution_authorization import authorize_once, require_tool_permission, require_historical_business
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    loop, _ = core_engine
    owners = []
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    for label in ('A', 'B'):
        original = f'独立分析{label}：报告 orders 实际记录数。'
        from tests.test_native_business_contracts import seed as _qualify_original_inputs
        _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
        author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True}, authorization_permissions='all')
        loop.client = loop.auxiliary_llm_client = author
        declare_review_original(loop, original=original)
        events = list(loop.stream_turn(original))
        assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
        owners.append(loop.context.analysis_state.active_business_requirement_id)
    assert owners[0] != owners[1]
    native_operation_request(loop, '仅继续独立分析A，不能操作独立分析B。', ['continue_analysis'])
    permission = scope(operations=('business_change', 'inspection', 'description'))
    permission['businesses'] = [owners[0]]
    author = FixedAuthorizationClient(permitted='all', business_scope=permission)
    loop.auxiliary_llm_client = author
    authorize_once(loop, proposed=[ToolCall('bad-context', 'continue_analysis', {'task_id': owners[1]})])
    assert author.requests[0]['prior_business']
    for confirmed in (False, True):
        with pytest.raises(ContractError, match='C14 业务范围'):
            require_historical_business(loop, owners[1], confirmed=confirmed)
    with pytest.raises(ContractError, match='超出本请求'):
        require_tool_permission(loop, 'continue_analysis', {'task_id': owners[1]})
    assert not any((r['tool_name'] == 'continue_analysis' for r in loop.context.analysis_state.tool_receipts))
    rid, result = native_tool_receipt(loop, 'automatic', 'continue_analysis', {'task_id': owners[0]})
    assert rid and result['business_requirement_id'] == owners[0], result
    assert len(author.requests) == 1


@pytest.mark.parametrize('fault',['missing','digest','rehashed_source','owner','method','parameters'])
def test_actual_dispatch_originals_cannot_be_replaced_by_receipt_or_header_edits(core_engine,fault):
    import hashlib,json
    from pathlib import Path
    from data_agent.agent.publication.facts import load_execution_binding
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.config import get_config
    from tests.support.publication_runtime import native_tool_receipt
    loop,_=core_engine
    authorize(loop,scope(operations=('description','inspection')))
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']})
    assert rid and result['shape']['rows']==12
    assert next(f['stats']['sum'] for f in result['field_statistics'] if f['name']=='amount')==180
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    original=load_execution_binding(loop.context,receipt)
    assert original['method_parameters']['name']=='orders'
    ref=receipt['execution_binding_ref']
    path=get_config().sessions_resolved/loop.session_id/ref['path']
    if fault=='missing':path.rename(path.with_suffix('.preserved'))
    elif fault=='digest':ref['sha256']='sha256:'+'0'*64
    else:
        if fault=='rehashed_source':original['input_data_identities']['orders']['fingerprint']='sha256:'+'0'*64
        elif fault=='owner':original['session_id']='foreign_session'
        elif fault=='method':original['method']='preview_data'
        else:original['method_parameters']['record_count']=False
        path.write_text(json.dumps(original,ensure_ascii=False),encoding='utf-8')
        ref['sha256']='sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises((ContractError,OSError)):
        load_execution_binding(loop.context,receipt)


@pytest.mark.parametrize('fault',['bytes','missing'])
def test_bad_current_c14_original_stops_before_semantic_review_with_same_products(core_engine,fault):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_terminal_draft
    loop,cfg=core_engine
    author=authorize(loop,scope())
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','sum_columns':['amount']})
    assert rid and next(row['stats']['sum'] for row in result['field_statistics'] if row['name']=='amount')==180
    prepared=native_terminal_draft(loop)
    service=runtime._publication_service_for(loop,prepared)
    material=loop._publication_runtime.review_context['current_disclosure']
    path=cfg.sessions_resolved/loop.session_id/material['authorization']['response_ref']['path']
    original=path.read_bytes()
    try:
        if fault=='bytes':path.write_bytes(original+b' ')
        else:path.unlink()
        with pytest.raises((ContractError,OSError)):
            runtime._publication_service_for(loop,prepared)
        assert not getattr(loop,'_publication_audit_used',False) and len(author.requests)==1
        assert loop._publication_service is service and not loop.context.analysis_state.accepted_answers
    finally:path.write_bytes(original)
    assert runtime._publication_service_for(loop,prepared) is service
