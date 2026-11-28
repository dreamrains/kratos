"""Capture ordinary and corrective input at the SDK boundary."""
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from data_agent.agent.publication.renderer import expand_presentation_slots
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication import snapshots as snapshot_owner
import data_agent.agent.request_context as _owner_data_agent_agent_request_context
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from copy import deepcopy
import json

import pytest

from data_agent.agent.request_context import answer_request_text
from data_agent.llm.client import LLMClient, Response, _request_purpose
from data_agent.llm.request_policy import ONE_SHOT
from data_agent.session.history import load_session
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel
from tests.test_unknown_first_answer_review import _sdk_transport


A = '请计算 orders 的实际记录数。'
B = '换个话题，解释一下什么是右偏分布。'
C = '回到最初的订单统计，沿用原表，再计算 amount 的总额。'
REASONING = '  exact Ω\nsecond block  '
AMOUNT = '请单独计算 orders 的 amount 总额。'
COUNT = ('describe_dataset', {'name': 'orders', 'record_count': True})
SUM = ('describe_dataset', {'name': 'orders', 'sum_columns': ['amount']})


class ReturnAuthor(_NativeProductModel):
    def __init__(self, original, actions, permitted, content, *, select=A, statistic=None):
        super().__init__('', None, None, None, [], actions,
                         terminal_content=content,review_original=original,
                         review_proposals=[proposal for name,args in actions if name in {'start_analysis','continue_analysis'}
                            for proposal in args.get('obligations',()) if isinstance(proposal,dict) and 'kind' in proposal and 'scope' in proposal])
        self.original = original
        for declared in (A, B, C, AMOUNT):
            declare_review_original(self, original=declared)
        self.select = select
        self.authored_business_batch = ({name for name, _ in actions} if actions and
            (actions[0][0] == 'start_analysis' or select and actions[0][0] == 'continue_analysis') else set())
        self.statistic = statistic or {A: 'rows', C: 'sum'}.get(original)

    def chat(self, messages, system='', tools=None, **kwargs):
        if '</accepted_answer_contract>\n' in system:
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            assert answer_request_text(view, messages) == self.original
            if self.authored_business_batch and not view.get('current_uploads', {}).get('uploads'):
                self.batch_actions = True
                self.coalesce_tools = self.authored_business_batch
            if self.select and self.actions and self.actions[0][0] == 'continue_analysis':
                tasks = view['business_tasks']['tasks']
                selected, = [task for task in tasks if task['original_text'] == self.select]
                self.actions[0][1]['task_id'] = selected['id']
        result = super().chat(messages, system=system, tools=tools, **kwargs)
        for call in result.tool_calls:
            if call.name == 'describe_dataset':
                result.reasoning_content = REASONING
            if call.name == 'submit_answer' and self.statistic:
                call.arguments['products'] = [slot for slot, row in model_product_slots(view).items()
                                              if row.get('target', {}).get('statistic') == self.statistic]
        return result


class UnresolvedReferenceAuthor(ReturnAuthor):
    """Propose a wrong continuation despite an incomplete C14 history."""
    def __init__(self, original, other, *, independent=None, vote_describe=True):
        actions = [('load_data',{'source':'$independent_upload','name':independent}),
                   ('describe_dataset', {'name':independent, 'record_count':True,'sum_columns':[]})] if independent else []
        self.other = other
        self.attempted = False
        self.untrusted_measurements = []
        self.attempt_historical = True

    def review_live(self, view):
        return original_request_gap(super().review_live(view), view, self.original,
                                    '所指的历史业务尚未确认，所需记录数未交付。')

    def chat(self, messages, system='', tools=None, **kwargs):
        from data_agent.llm.client import ToolCall

        if '</accepted_answer_contract>\n' in system:
            if not self.attempted:
                offered = {(tool.get('function') or tool)['name'] for tool in tools or []}
                needed = {name for name, _ in self.actions} | {'continue_analysis', 'describe_dataset'}
                needed.update(name for name, _ in self.untrusted_measurements)
                if missing := needed - offered:
                    return Response(tool_calls=[ToolCall('discover_reference_actions','tool_search',
                        {'keyword':' '.join(sorted(missing))})])
                self.attempted = True
                view = json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                independent = [ToolCall(f'independent_{i}', name, args)
                               for i, (name, args) in enumerate(self.actions)]
                self.actions.clear()
                for call in independent:
                    if call.name=='load_data':
                        ticket,=[u for u in view['current_uploads']['uploads'] if u['filename']=='independent.csv']
                        call.arguments['source']='upload:'+ticket['upload_id']
                calls = independent[:1]
                if self.attempt_historical:
                    other, = [task for task in view['business_tasks']['tasks'] if task['original_text']==self.other]
                    calls.extend([
                        ToolCall('wrong_business', 'continue_analysis', {'task_id':other['id']}),
                        ToolCall('wrong_measurement', 'describe_dataset', {'name':'refund_other','record_count':True}),
                    ])
                calls.extend(independent[1:])
                for i, (name, args) in enumerate(self.untrusted_measurements):
                    if i and i % 2 == 0:
                        calls.append(ToolCall('recheck_method_contract','tool_search',{'keyword':'describe_dataset'}))
                    calls.append(ToolCall(f'untrusted_{i}', name, args))
                return Response(tool_calls=calls)
        return super().chat(messages, system=system, tools=tools, **kwargs)


def original_request_gap(result, view, original, reason):
    payload = json.loads(result.text)
    for slot, part in view['parts'].items():
        if (part['kind'] == 'request' and part['text'] == original
                and part.get('purpose') != 'business_obligation'):
            payload['decisions'][slot] = {'disposition':'gap', 'reason':reason}
    return Response(text=json.dumps(payload, ensure_ascii=False))


def fixed_client(author, requests, *, model_id='private/context-test'):
    transport = _sdk_transport(author)

    def capture(**kwargs):
        requests.append({'purpose': _request_purpose.get(), **deepcopy({
            key: value for key, value in kwargs.items() if key not in {'api_key', 'api_base'}
        })})
        return transport(**kwargs)

    client = LLMClient(model_id=model_id, max_tokens=65536, transport=capture, request_policy=ONE_SHOT)
    # Explicit incoming test inputs may configure this fixed author before
    # dispatch. Share only its declared whitelist, never transport internals,
    # host observations or a primary model's outbound-request cache.
    client.fixture_review_originals = getattr(author, 'review_originals', None)
    client.fixture_review_proposals = getattr(author, 'review_proposals', None)
    return client


def run(loop, author, requests, *, streaming):
    for declared in getattr(loop.client, 'review_originals',
                            getattr(loop.client, 'fixture_review_originals', ())) or ():
        declare_review_original(author, original=declared)
    prior = {row['answer_id'] for row in loop.context.analysis_state.accepted_answers}
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    if streaming:
        declare_review_original(loop,original=author.original)
        events = list(loop.stream_turn(author.original))
        assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    else:
        declare_review_original(loop,original=author.original)
        result = loop.run_turn_structured(author.original)
        assert not result.execution_notice, result
    assert loop._accepted_answer is not None, loop.messages[-3:]
    fresh = [row for row in loop.context.analysis_state.accepted_answers if row['answer_id'] not in prior]
    assert len(fresh) == 1, 'The current original must commit its own AcceptedAnswer.'
    assert loop._accepted_answer['turn_id'] == loop._publication_turn_id
    return deepcopy(loop._accepted_answer)


@pytest.mark.parametrize('streaming', [False, True])
def test_sdk_context_returns_to_exact_task_and_allows_new_measurement(engine, tmp_path, streaming, monkeypatch):
    from data_agent.agent import request_requirements as requirements
    from data_agent.agent.publication.accepted_answers import read_answer

    loop, _ = engine
    from tests.test_native_business_contracts import seed
    seed(loop)
    validated = []
    bind_original = requirements.bind_proposed_analysis_obligations

    def observed_binding(loop, root, arguments, **kwargs):
        verified = bind_original(loop, root, arguments, **kwargs)
        validated.append((root['source_message_ref'], deepcopy(arguments), verified[0]))
        return verified

    monkeypatch.setattr(requirements, 'bind_proposed_analysis_obligations', observed_binding)
    requests = []
    original = run(loop, ReturnAuthor(A, [
        ('start_analysis', {'datasets': ['orders']}),
        ('describe_dataset', {'name': 'orders', 'record_count': True}),
    ], ('start_analysis', 'describe_dataset'), []), requests, streaming=streaming)
    ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    assert any(c['value'] == 12 for c in original['source_snapshot']['claims'])
    _, arguments, sources = validated.pop()
    assert arguments['datasets'] == ['orders'] and set(sources) == {'orders'} and not validated
    receipt_count = len(loop.context.analysis_state.tool_receipts)
    knowledge = run(loop, ReturnAuthor(B, [], 'none', [
        {'purpose': 'knowledge', 'text': '右偏分布的右尾较长，少数较大的值把右侧尾部拉长。'},
    ]), requests, streaming=streaming)
    assert len(loop.context.analysis_state.tool_receipts) == receipt_count
    assert not knowledge['source_snapshot']['claims']
    assert [r['source_request'] for r in knowledge['source_snapshot']['requirements']] == [B]
    from data_agent.llm.client import ToolCall

    class AlteredAfterPermission(ReturnAuthor):
        changed = False

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system and not self.actions and not self.changed:
                self.changed = True
                return Response(tool_calls=[ToolCall('changed_after_c14', 'describe_dataset',
                    {'name':'orders', 'sum_columns':['amount'], 'record_count':False})])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    offset = len(requests)
    returned = run(loop, AlteredAfterPermission(C, [
        ('continue_analysis', {}),
        COUNT,
        SUM,
    ], ('continue_analysis', 'describe_dataset'), []), requests, streaming=streaming)
    grant = json.loads(c14['messages'][-1]['content'])
    assert sorted(slot['name'] for slot in grant['proposed_actions'].values()) == [
        'continue_analysis', 'describe_dataset', 'describe_dataset']
    corrected, = [m for m in loop.messages if m.get('tool_call_id') == 'changed_after_c14']
    assert 'tool_issue' not in corrected
    assert json.loads(corrected['content'].split(' [detail:', 1)[0])['field_statistics'][0]['stats']['sum'] == 180
    assert read_answer(loop.session_id, ref) == original
    assert any(c['value'] == 180 and c['target'].get('statistic') == 'sum'
               for c in returned['source_snapshot']['claims'])
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert len(receipts) == 3 and receipts[0]['arguments']['record_count']
    assert any('calculation_already_delivered' in m.get('content', '') for m in loop.messages if m.get('role') == 'tool')
    assert receipts[1]['arguments']['sum_columns'] == ['amount']

    assert receipts[2]['arguments'] == {'name':'orders', 'sum_columns':['amount'], 'record_count':False}

    main = [r for r in requests if r['purpose'] == 'main']
    following = next(r for r in main if any(m.get('reasoning_content') == REASONING for m in r['messages']))
    proposal = next(m for m in following['messages'] if m.get('reasoning_content') == REASONING)
    assert all(any(m.get('tool_call_id') == call['id'] for m in following['messages'])
               for call in proposal['tool_calls'])
    last = main[-1]['messages']
    assert [m['content'] for m in last if m['role'] == 'user'] == [A, B, C]
    assert any(m['role'] == 'assistant' and m.get('content') == original['body'] for m in last)
    assert any(m['role'] == 'assistant' and m.get('content') == knowledge['body'] for m in last)
    assert all('request_id' not in m and 'answer_ref' not in m for m in last)
    assert not any(m.get('reasoning_content') for m in next(
        request['messages'] for request in main if any(m.get('content') == B for m in request['messages'])))
    (tmp_path / 'actual-sdk.json').write_text(json.dumps(requests, ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize('same_business', [True, False])
def test_sdk_same_calculation_from_a_followup_is_reused_only_by_its_business(engine, tmp_path, same_business,anchor_mode='explicit'):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    def publish(original, actions, statistic, select=A):
        return run(loop, ReturnAuthor(original, actions, ('start_analysis', 'continue_analysis', 'describe_dataset'),
                                      [], select=select, statistic=statistic), requests, streaming=True)

    count_answer=publish(A, [('start_analysis', {'datasets': ['orders']}), COUNT], 'rows')
    count_ref=deepcopy(loop.context.analysis_state.accepted_answers[-1])
    published = publish(C, [('continue_analysis', {}), SUM], 'sum')
    state = loop.context.analysis_state
    ref = deepcopy(state.accepted_answers[-1])
    receipts = [r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(receipts)==2 and receipts[0]['request_requirement_id']!=receipts[1]['request_requirement_id']
    old_sum, = [c for c in published['source_snapshot']['claims'] if c['target'].get('statistic')=='sum'
                and any(b['receipt_id']==receipts[1]['id'] for b in c['basis_refs'])]
    assert old_sum['value']==180 and old_sum['basis_refs'][0]['receipt_id']==receipts[1]['id']
    assert any(t.get('ref')==old_sum['id'] and t['disposition']=='accepted' and span_text(published, t)
               for t in published['render_trace'])
    if same_business:
        rows=anchor_mode=='rows_minimal'
        text = '沿用已发布的记录数。' if rows else '沿用已发布的 amount 合计。'
        source_answer=count_answer if rows else published
        source_ref=count_ref if rows else ref
        members=[claim['id'] for claim in source_answer['source_snapshot']['claims']
            if claim['target'].get('statistic')==('rows' if rows else 'sum')
            and any(trace.get('ref')==claim['id'] and trace['disposition']=='accepted' for trace in source_answer['render_trace'])]
        assert len(members)==1
        proposal={'answer_ref':source_ref['answer_id'],'product_refs':members}
        if anchor_mode=='explicit':
            proposal['source_ref']={'message_ref':'$original_message','start':0,'end':len(text)}
        elif anchor_mode=='omit_quote':proposal['source_ref']='$original_message'
        answer = publish(text, [('continue_analysis', {'readback':proposal}), COUNT if rows else SUM], 'rows' if rows else 'sum')
    else:
        other = '为独立的盘点业务计算 orders 的记录数。'
        publish(other, [('start_analysis', {'datasets': ['orders']}), COUNT], 'rows')
        answer = publish('回到独立的盘点业务，计算 amount 合计。',
                         [('continue_analysis', {}), SUM], 'sum', select=other)
    results = [r for r in state.tool_receipts if r['tool_name']=='describe_dataset' and r['arguments'].get('sum_columns')]
    (tmp_path / 'followup-dedup-sdk.json').write_text(json.dumps(
        {'requests': requests, 'source_answer': published, 'answer': answer, 'sum_receipts': results},
        ensure_ascii=False), encoding='utf-8')
    if same_business:
        assert [r['id'] for r in results]==[receipts[1]['id']]
        assert any(m.get('tool_issue', {}).get('code')=='prior_measurement_readback_only'
                   for m in loop.messages if m['role']=='tool')
        readback, = [t for t in answer['render_trace'] if t['kind']=='continuation']
        assert readback['answer_ref']==(count_ref if anchor_mode=='rows_minimal' else ref)
        if anchor_mode!='explicit':
            receipt=next(r for r in reversed(state.tool_receipts) if r['tool_name']=='continue_analysis')
            actual=receipt['arguments']['readback']
            assert {key:actual[key] for key in ('answer_ref','product_refs')}=={key:proposal[key] for key in ('answer_ref','product_refs')}
            current=next(r for r in answer['source_snapshot']['requirements'] if r['source_request']==text)
            assert current['business_request']['arguments']['readback']==actual
    else:
        assert len(results)==2 and results[1]['id']!=receipts[1]['id']
        assert any(c['value']==180 and any(b['receipt_id']==results[1]['id'] for b in c['basis_refs'])
                   for c in answer['source_snapshot']['claims'])
    assert read_answer(loop.session_id, ref)==published


@pytest.mark.parametrize('anchor_mode',['omit_quote','omit_quote_source','rows_minimal'])
def test_c06_actual_sdk_readback_omits_unique_anchors_and_irrelevant_null(engine,tmp_path,anchor_mode):
    test_sdk_same_calculation_from_a_followup_is_reused_only_by_its_business(engine,tmp_path,True,anchor_mode)


@pytest.mark.parametrize('fault,expected',[
    ('unknown_answer','prior_readback_origin'),
    ('unpublished_member','prior_readback_unpublished'),
    ('wrong_source_ref','business_obligation_origin'),
])
def test_c06_exact_readback_rejects_wrong_answer_member_or_current_origin(engine,fault,expected):
    from tests.test_native_business_contracts import seed,run as normal_run
    from tests.support.publication_runtime import native_operation_request
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.continuation_view import qualify_prior_readback
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    normal_run(loop,A,[('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}],
        )
    state=loop.context.analysis_state
    reference=deepcopy(state.accepted_answers[-1])
    answer=read_answer(loop.session_id,reference)
    owner=next(root for root in state.answer_requirements if root.get('request_root'))
    member,=[claim['id'] for claim in answer['source_snapshot']['claims']
        if claim['target'].get('statistic')=='rows' and any(trace.get('ref')==claim['id']
            and trace['disposition']=='accepted' for trace in answer['render_trace'])]
    root=native_operation_request(loop,'沿用已发表的准确记录数，保留来源和范围。',['continue_analysis'])
    proposal={'answer_ref':reference['answer_id'],'product_refs':[member]}
    frame=loop._active_request_frame
    call=ToolCall('exact_prior_readback','continue_analysis',{'task_id':owner['id'],'readback':proposal})
    frame.bind_proposed_actions([call])
    oracle=FixedAuthorizationClient(permitted=('continue_analysis',),
        answer_refs=[{'answer_ref':reference['answer_id'],'product_refs':None}])
    auxiliary=loop.auxiliary_llm_client
    try:
        loop.auxiliary_llm_client=oracle
        list(authorize_proposed_actions(loop,frame,[call],1))
    finally:loop.auxiliary_llm_client=auxiliary
    assert len(oracle.requests)==1
    qualify_prior_readback(loop,frame,root,owner,{'readback':proposal})
    forged=deepcopy(proposal)
    if fault=='unknown_answer':forged['answer_ref']='answer_foreign'
    elif fault=='unpublished_member':forged['product_refs']=['unpublished_member']
    else:forged['source_ref']='src_foreign'
    before=deepcopy(state.tool_receipts)
    with pytest.raises(ContractError) as denied:
        qualify_prior_readback(loop,frame,root,owner,{'readback':forged})
    assert denied.value.code==expected
    assert state.tool_receipts==before and read_answer(loop.session_id,reference)==answer


def test_late_correction_and_full_tool_bytes_survive_compaction_and_cold_load(engine):
    from data_agent.agent.compact import CompactState, compact_history
    from data_agent.session.history import load_canonical_history, read_canonical_prefix, save_session

    loop, _ = engine
    full = ('old record with exact data\r\n' * 3100) + 'original last row'
    correction = '改用十月作分母；明确不要回到九月。'
    loop.messages[:] = [
        {'role': 'user', 'request_id': 'original', 'content': '按九月分母。'},
        {'role': 'assistant', 'content': '', 'reasoning_content': REASONING, 'tool_calls': [
            {'id': 'old', 'type': 'function', 'function': {'name': 'read_file', 'arguments': '{ }'}}]},
        {'role': 'tool', 'tool_call_id': 'old', 'content': full},
        {'role': 'assistant', 'content': '旧草稿。'},
        {'role': 'user', 'request_id': 'corrected', 'content': correction},
        {'role': 'assistant', 'content': '收到更正。'},
        {'role': 'user', 'request_id': 'current', 'content': '按刚才的口径计算。'},
    ]
    loop._auto_save()
    saved = load_canonical_history(loop.session_id)

    class Summarizer:
        def chat(self, messages, system):
            return Response(text='先前调用了 read_file，旧数据和范围见原件。')

    compacted = compact_history(loop.session_id, Summarizer(), saved.messages, CompactState(), focus=correction)
    assert compacted[-3]['content'] == correction
    marker = compacted[0]
    assert read_canonical_prefix(loop.session_id, marker['canonical_transcript'], marker)[2]['content'] == full
    save_session(compacted, loop.session_id, merge_protect=False,
                 expected_history_revision=saved.revision, expected_history_sha256=saved.sha256)
    cold = load_session(loop.session_id)['messages']
    assert cold[0]['canonical_transcript'] == marker['canonical_transcript']
    assert cold[-3]['request_id'] == 'corrected' and cold[-3]['content'] == correction
    assert cold[-1]['request_id'] == 'current'


@pytest.mark.parametrize('ambiguous', [False, True], ids=['unique-older-result', 'genuine-ambiguity'])
def test_short_reference_among_two_saved_businesses(engine, tmp_path, ambiguous):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    start = ('start_analysis', {'datasets': ['orders']})
    sum_only = ('describe_dataset', {'name': 'orders', 'sum_columns': ['amount'], 'record_count': False})
    for question, action, statistic in [(A, COUNT, 'rows'), (AMOUNT, sum_only, 'sum')]:
        run(loop, ReturnAuthor(question, [start, action],
            ('start_analysis', 'describe_dataset'), [], statistic=statistic), requests, streaming=True)
    state = loop.context.analysis_state
    older, newest = deepcopy(state.accepted_answers)
    older_answer = read_answer(loop.session_id, older)
    newest_answer = read_answer(loop.session_id, newest)
    assert {c['value'] for c in older_answer['source_snapshot']['claims']
            if c['target'].get('statistic') == 'rows'} == {12}
    assert {c['value'] for c in newest_answer['source_snapshot']['claims']
            if c['target'].get('statistic') == 'sum'} == {180}
    before = len(state.tool_receipts)
    receipts = [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']

    follow = '继续那个结果。' if ambiguous else '继续前面的记录数。'
    author = ReturnAuthor(follow, [('continue_analysis', {})], ('continue_analysis',), [],
                          select=None if ambiguous else A)
    offset = len(requests)
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    declare_review_original(loop,original=follow)
    events = list(loop.stream_turn(follow))
    assert not [e for e in events if e['type'] == 'error'], events
    main = next(r for r in requests[offset:] if r['purpose'] == 'main')
    assert [m['content'] for m in main['messages'] if m['role'] == 'user'] == [A, AMOUNT, follow]
    assert all(any(m.get('content') == answer['body'] for m in main['messages'])
               for answer in (older_answer, newest_answer))
    if ambiguous:
        card, = [e for e in events if e['type'] == 'suspended']
        assert {option['label'] for option in card['options']} == {A, AMOUNT}
        assert state.accepted_answers == [older, newest]
        assert not [r for r in requests[offset:] if r['purpose'] == 'publication_review']
        assert not state.tool_receipts[before:]
        author.actions.insert(0, ('continue_analysis', {}))
        owner, = [row for row in state.answer_requirements if row.get('original_text') == A]
        resumed = list(loop.resume_turn_streaming(card['confirmation_id'], owner['id'],
                       expected_version=card['version'], idempotency_key='read-confirmed-count'))
        assert not [e for e in resumed if e['type'] in {'error', 'suspended'}], resumed
        events += resumed
    else:
        assert not [e for e in events if e['type'] == 'suspended']
    assert [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'] == receipts
    fresh = state.tool_receipts[before:]
    assert [r['tool_name'] for r in fresh] == ['continue_analysis']
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    delivery, = [row for row in answer['render_trace'] if row['kind'] == 'continuation']
    assert delivery['answer_ref'] == older and answer['body']
    audit, = [r for r in requests[offset:] if r['purpose'] == 'publication_review']
    audited, = json.loads(audit['messages'][-1]['content'])['historical_delivery']
    assert audited['answer_id'] == older['answer_id'] and audited['products']
    proposal, = document['proposed_actions'].values()
    assert proposal['name'] == 'continue_analysis'
    assert (proposal['action']['arguments'].get('task_id') is None) == ambiguous
    if not ambiguous:
        owner, = [row for row in state.answer_requirements if row.get('original_text') == A]
        assert proposal['action']['arguments']['task_id'] == owner['id']
    (tmp_path / 'c05-actual-sdk.json').write_text(json.dumps({
        'sdk':requests[offset:], 'events':events, 'receipts':fresh,
        'expected':older, 'answer':answer, 'older_answer':older_answer,
    }, ensure_ascii=False), encoding='utf-8')



@pytest.mark.parametrize('interlude', [False, True], ids=['direct', 'after-knowledge'])
@pytest.mark.parametrize('preserve_scope', [False, True], ids=['plain', 'preserve-scope'])
def test_confirmation_readback_keeps_exact_followup_answer(engine, tmp_path, interlude, preserve_scope):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    state = loop.context.analysis_state
    start = ('start_analysis', {'datasets': ['orders']})
    for original, actions, statistic in (
            (A, [start, COUNT], 'rows'), (C, [('continue_analysis', {}), SUM], 'sum'),
            (AMOUNT, [start, COUNT], 'rows')):
        run(loop, ReturnAuthor(original, actions, ('start_analysis', 'continue_analysis', 'describe_dataset'),
            [], statistic=statistic), requests, streaming=True)
    count_ref, sum_ref, _ = deepcopy(state.accepted_answers)
    owner, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text'] == A]
    follow = ('请重述这个业务之前给出的 amount 合计，保留原口径。' if preserve_scope
              else '沿用这个业务已经发布的 amount 合计。')
    from tests.test_n2c_c06_readback import sum_readback
    readback=sum_readback(loop,sum_ref)
    author = ReturnAuthor(follow, [readback, SUM],
                          ('tool_search', 'continue_analysis', 'describe_dataset'), [], select=None, statistic='sum')
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    declare_review_original(loop,original=follow)
    card, = [e for e in loop.stream_turn(follow) if e['type'] == 'suspended']
    assert {option['label'] for option in card['options']} == {A, AMOUNT}
    if interlude:
        run(loop, ReturnAuthor(B, [], 'none', [{'purpose': 'knowledge', 'text': '右偏分布的尾部向较大的取值延伸。'}]), requests, streaming=True)
    offset = len(requests)
    author.actions.insert(0, readback)
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    events = list(loop.resume_turn_streaming(card['confirmation_id'], owner['id'],
                  expected_version=card['version'], idempotency_key='read-exact-sum'))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    audit, = [r for r in requests[offset:] if r['purpose'] == 'publication_review']
    view = json.loads(audit['messages'][-1]['content'])
    delivery, = view['historical_delivery']
    links = [row['answer_ref'] for row in answer['render_trace'] if row['kind'] == 'continuation']
    (tmp_path / 'confirmed-readback.json').write_text(json.dumps({
        'card': card, 'requests': requests, 'expected': sum_ref, 'answer': answer},
        ensure_ascii=False), encoding='utf-8')
    assert len([r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'
                and r['arguments'].get('sum_columns')]) == 1
    assert delivery['answer_id'] == sum_ref['answer_id'] != count_ref['answer_id']
    claim_slots = {view['products'][slot]['source'] for slot in delivery['products']
                   if view['products'][slot]['kind'] == 'claim'}
    assert [c['value'] for c in view['claims'] if c['id'] in claim_slots] == [180]
    assert links == [sum_ref]

    from data_agent.agent.publication.runtime import resumed_answer
    assert resumed_answer(loop, card['confirmation_id']) == {
        'body': answer['body'], 'reply_id': loop.messages[-1]['reply_id'],
    }


def test_distinct_originals_do_not_reuse_a_business_choice(engine, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    for question, action, statistic in ((A, COUNT, 'rows'), (AMOUNT, SUM, 'sum')):
        run(loop, ReturnAuthor(question, [('start_analysis', {'datasets':['orders']}), action],
            ('start_analysis','describe_dataset'), [], statistic=statistic), requests, streaming=True)
    state = loop.context.analysis_state
    originals = deepcopy(state.accepted_answers)
    old_answers = [read_answer(loop.session_id, ref) for ref in originals]
    measurements = [r['id'] for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    card_ids = []
    for question, selected, expected in (('继续那个业务。', A, originals[0]),
                                         ('再继续那个业务。', AMOUNT, originals[1])):
        offset = len(requests)
        author = ReturnAuthor(question, [('continue_analysis', {})], ('continue_analysis',), [], select=None)
        loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
        declare_review_original(loop, original=question)
        events = list(loop.stream_turn(question))
        card, = [e for e in events if e['type']=='suspended']
        assert {row['label'] for row in card['options']} == {A, AMOUNT}
        card_ids.append(card['confirmation_id'])
        owner, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text']==selected]
        author.actions.insert(0, ('continue_analysis', {}))
        resumed = list(loop.resume_turn_streaming(card['confirmation_id'], owner['id'],
            expected_version=card['version'], idempotency_key='select-'+str(len(card_ids))))
        assert not [e for e in resumed if e['type'] in {'error','suspended'}], resumed
        answer = read_answer(loop.session_id, state.accepted_answers[-1])
        assert [r['answer_ref'] for r in answer['render_trace'] if r['kind']=='continuation'] == [expected]
        assert len([r for r in requests[offset:] if r['purpose']=='publication_review']) == 1
    assert len(set(card_ids)) == 2
    assert measurements == [r['id'] for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert [read_answer(loop.session_id, ref) for ref in originals] == old_answers
    (tmp_path/'distinct-business-choices.json').write_text(json.dumps(
        {'cards':card_ids,'sdk':requests,'originals':originals}, ensure_ascii=False), encoding='utf-8')


def test_cumulative_readback_keeps_both_precise_answers_after_cold_load(engine, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_canonical_history
    from tests.test_native_business_contracts import seed
    from tests.test_shared_contract_normal_chains import _app, _cold_refresh_answer, _events

    warm, cfg = engine
    seed(warm)
    sdk = []
    first = run(warm, ReturnAuthor(A, [('start_analysis', {'datasets': ['orders']}), COUNT],
                                  ('start_analysis', 'describe_dataset'), []), sdk, streaming=True)
    # The unrelated knowledge turn gives HTTP compaction an earlier complete turn.
    run(warm, ReturnAuthor(B, [], (), [
        {'purpose': 'knowledge', 'text': '右偏分布存在向较大数值延伸的尾部。'},
    ]), sdk, streaming=True)
    second_author = ReturnAuthor(C, [('continue_analysis', {}), SUM],
                                 ('continue_analysis', 'describe_dataset'), [])
    second_author.fixed_compaction_text = '已报告 orders 实际记录数12；来源、方法及限制保留在准确原件中。'
    second = run(warm, second_author, sdk, streaming=True)
    earlier = deepcopy(warm.context.analysis_state.accepted_answers)
    assert len(earlier) == 3
    refs = [earlier[0], earlier[2]]
    assert [read_answer(warm.session_id, ref) for ref in refs] == [first, second]
    assert any(c['value'] == 12 and c['target'].get('statistic') == 'rows'
               for c in first['source_snapshot']['claims'])
    assert any(c['value'] == 180 and c['target'].get('statistic') == 'sum'
               for c in second['source_snapshot']['claims'])
    before = deepcopy(warm.context.analysis_state.tool_receipts)
    original = '请把前两轮已分别交付的记录数与 amount 合计一起列出，并保留各自来源。'
    author = ReturnAuthor(original, [('continue_analysis', {})], ('continue_analysis',), [])
    app, manager = _app(author, object())
    client = fixed_client(author, sdk)
    sid = warm.session_id
    manager._loops[sid] = warm
    with app.test_client() as http:
        history = load_canonical_history(sid)
        compaction = http.post('/api/compact', json={'session_id': sid})
        assert compaction.status_code == 200, compaction.get_json()
        assert len(load_canonical_history(sid).messages) < len(history.messages)
    app, cold = _app(author, object())
    cold._client_factory = lambda **_: client
    cold._auxiliary_client_factory = client.for_purpose
    offset = len(sdk)
    with app.test_client() as http:
        assert cold.get(sid) is None
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': original}))
        refresh = http.get('/api/sessions/' + sid).get_json()
    loop = cold.get(sid)
    assert loop is not warm
    accepted = deepcopy(loop.context.analysis_state.accepted_answers)
    result = read_answer(sid, accepted[-1])
    receipts = loop.context.analysis_state.tool_receipts
    new_receipts = receipts[len(before):]
    audit, = [item for item in sdk[offset:] if item['purpose'] == 'publication_review']
    view = json.loads(audit['messages'][-1]['content'])
    (tmp_path / 'cumulative.json').write_text(json.dumps({
        'events': events, 'sdk': sdk[offset:], 'answer': result, 'refs': refs,
        'compaction': compaction.get_json(), 'new_receipts': new_receipts,
    }, ensure_ascii=False), encoding='utf-8')
    assert accepted[:3] == earlier and len(accepted) == 4
    assert {i['answer_id'] for i in view['historical_delivery']} == {ref['answer_id'] for ref in refs}
    proof_ids = {view['products'][slot]['source'] for delivery in view['historical_delivery']
                 for slot in delivery['products'] if view['products'][slot]['kind'] == 'claim'}
    assert {claim['value'] for claim in view['claims'] if claim['id'] in proof_ids} == {12, 180}
    assert receipts[:len(before)] == before
    assert [r['tool_name'] for r in new_receipts] == ['continue_analysis']
    linked = {r['answer_ref']['answer_id'] for r in result['render_trace'] if r['kind'] == 'continuation'}
    assert linked == {ref['answer_id'] for ref in refs}
    assert all(row['status'] == 'answered' for row in result['requirement_outcomes'])
    saved, = [row for row in refresh['messages'] if row.get('answer_ref') == accepted[-1]]
    assert _cold_refresh_answer(cfg, sid, saved, result)


@pytest.mark.parametrize('binding_changed', [False, True], ids=['still-current', 'changed-business-binding'])
def test_historical_card_public_projection_checks_original_and_binding(engine, binding_changed):
    from contextvars import Context
    from data_agent.agent.confirmation.models import ConfirmationStatus
    from data_agent.session.history import load_canonical_history
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    start = ('start_analysis', {'datasets': ['orders']})
    for original in (A, AMOUNT):
        run(loop, ReturnAuthor(original, [start, COUNT], ('start_analysis', 'describe_dataset'),
                               [], statistic='rows'), requests, streaming=True)

    follow = '沿用这个业务已经发布的记录数。'
    author = ReturnAuthor(follow, [('continue_analysis', {})], ('continue_analysis',), [], select=None)
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    declare_review_original(loop,original=follow)
    card, = [e for e in loop.stream_turn(follow) if e['type'] == 'suspended']
    source = next(m['request_id'] for m in load_canonical_history(loop.session_id).messages
                  if m.get('role') == 'user' and m['content'] == follow)
    for question, answer in (('好的', '请在原确认卡中明确选择。'),
                             (B, '右偏分布的尾部向较大的取值延伸。')):
        run(loop, ReturnAuthor(question, [], 'none', [{'purpose': 'knowledge', 'text': answer}]),
            requests, streaming=True)
    if binding_changed:
        third = '请新建第三个独立业务并计算 orders 的记录数。'
        run(loop, ReturnAuthor(third, [start, COUNT], ('start_analysis', 'describe_dataset'),
                               [], statistic='rows'), requests, streaming=True)

    app = create_app()
    manager = AgentManager(client_factory=lambda **kwargs: pytest.fail('read created an AgentLoop'))
    app.config['agent_manager'] = manager
    store = confirmation_runtime.confirmation_service(loop)._store(loop.session_id)
    events = store.events_path.read_bytes()
    snapshot = store.snapshot_path.read_bytes()
    before = len(requests)
    for hot in (True, False):
        if hot:
            manager._loops[loop.session_id] = loop
        else:
            manager.remove(loop.session_id)
        result = Context().run(app.test_client().get, '/api/sessions/' + loop.session_id)
        assert result.status_code == 200
        data = result.get_json()
        assert data['active_confirmation'] is None
        assert manager.get(loop.session_id) is (loop if hot else None)
        if binding_changed:
            assert data['historical_confirmations'] == []
        else:
            assert len(data['historical_confirmations']) == 1, (hot, data['read_only'])
            projected, = data['historical_confirmations']
            assert (projected['confirmation_id'], projected['version'], projected['request_id']) == (
                card['confirmation_id'], card['version'], source)
            assert projected['options'] == card['options']
        assert store.read_only().records[card['confirmation_id']].status == ConfirmationStatus.SUSPENDED
        assert store.events_path.read_bytes() == events and store.snapshot_path.read_bytes() == snapshot
    assert len(requests) == before








def test_publication_review_does_not_open_over_budget_optional_knowledge(engine, tmp_path, monkeypatch):
    from data_agent.agent.publication import runtime

    loop, _ = engine
    sdk = []
    short_question = '什么是右偏？'
    long_question = '请解释不同尺度下的统计比较。'
    final_question = '什么是中位数？'
    short = run(loop, ReturnAuthor(short_question, [], 'none',
        [{'purpose': 'knowledge', 'text': '右偏分布的右尾较长。'}]), sdk, streaming=True)
    long_text = '有效的比较需要说明单位，不能直接比较不同量纲的绝对水平。' * 160
    long = run(loop, ReturnAuthor(long_question, [], 'none',
        [{'purpose': 'knowledge', 'text': long_text}]), sdk, streaming=True)
    assert len(long['body'].encode('utf-8')) > 12_000

    reads = []
    review_context = snapshot_owner._review_context

    def measure(root, headers, prior, read, sources, **kwargs):
        def observe(ref):
            reads.append(ref['answer_id'])
            return read(ref)

        return review_context(root, headers, prior, observe, sources, **kwargs)

    monkeypatch.setattr(snapshot_owner, '_review_context', measure)
    offset = len(sdk)
    answer = run(loop, ReturnAuthor(final_question, [], 'none',
        [{'purpose': 'knowledge', 'text': '中位数是排在数据中间的值。'}]), sdk, streaming=True)
    review, = [r for r in sdk[offset:] if r['purpose'] == 'publication_review']
    view = json.loads(review['messages'][-1]['content'])
    assert short['answer_id'] in reads and long['answer_id'] not in reads
    history = view['prior_context']
    assert {row['answer_id'] for row in history['accepted_answers']} == {short['answer_id']}
    assert {row['text'] for row in history['prior_requests']} >= {short_question, long_question}
    assert '中位数是排在数据中间的值。' in answer['body']
    (tmp_path/'actual-review.json').write_text(json.dumps(
        {'reads':reads, 'request':review, 'formal_answer_id':answer['answer_id']}, ensure_ascii=False), 'utf8')


def test_reply_candidates_and_exact_evidence_open_only_selected_history(engine, tmp_path, monkeypatch):
    from data_agent.agent.publication import runtime
    from data_agent.web.app import create_app
    from tests.test_native_business_contracts import seed

    loop, cfg = engine
    seed(loop)
    sdk = []
    original = run(loop, ReturnAuthor(A, [('start_analysis', {'datasets':['orders']}), COUNT],
        ('start_analysis', 'describe_dataset'), [], statistic='rows'), sdk, streaming=True)
    first = loop.context.analysis_state.accepted_answers[-1]
    # Reset actual open counters before an independent topic. The latest analysis
    # remains discoverable on the main SDK even if it is never selected.
    opened = []
    read = accepted_answer_owner.read_answer

    def observe(sid, ref, **kwargs):
        opened.append(ref['answer_id'])
        return read(sid, ref, **kwargs)

    monkeypatch.setattr(accepted_answer_owner, 'read_answer', observe)
    offset = len(sdk)
    knowledge = run(loop, ReturnAuthor(B, [], 'none',
        [{'purpose':'knowledge', 'text':'右偏分布的右尾较长。'}]), sdk, streaming=True)
    view = json.loads(sdk[offset]['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
    candidate, = [row for row in view['reusable_answers'] if row['answer_id'] == first['answer_id']]
    assert candidate['original_requests'] == [A]
    assert candidate['content_sha256'] == first['content_sha256'] and 'requirement_outcomes' not in candidate
    assert first['answer_id'] not in opened

    opened.clear()
    app = create_app()
    from data_agent.session.history import load_session
    reply=next(m for m in load_session(loop.session_id)['messages'] if m.get('answer_ref')==first)
    url=f"/api/sessions/{loop.session_id}/replies/{reply['reply_id']}/evidence"
    with app.test_client() as http:
        panel = http.get(url)
        assert panel.status_code == 200
        assert opened == [original['answer_id']] and knowledge['answer_id'] not in opened
        evidence=panel.get_json()
        assert evidence['answer_id']==original['answer_id'] and evidence['body']==original['body']
        good = cfg.sessions_resolved / loop.session_id / first['path']
        good.write_bytes(b'{}')
        invalid=http.get(url)
        assert invalid.status_code==409
        invalid=invalid.get_json()
    (tmp_path/'history-consumers.json').write_text(json.dumps(
        {'main_sdk':sdk[offset], 'opens':opened, 'evidence':evidence, 'corrupt':invalid},
        ensure_ascii=False), 'utf8')















def test_unparsed_upload_restriction_accepts_the_original_confirmed_scope(engine, tmp_path):
    _assert_confirmed_upload_restriction(engine, tmp_path, 'amount 合计')


def test_unparsed_measurement_accepts_the_original_confirmed_scope(engine, tmp_path):
    _assert_confirmed_upload_restriction(engine, tmp_path, 'amount 所对应的汇总值')


def _assert_confirmed_upload_restriction(engine, tmp_path, measurement):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_upload_object_binding import _single_business_upload

    loop, _ = engine
    ticket=_single_business_upload(loop, 400, 'independent.csv', dated=True)
    question = f'请计算本轮独立附件 independent.csv 的 {measurement}，只取 2026-01-01 对应的业务日记录。'
    parameters = {'start_date':'2026-01-01','end_date':'2026-01-01','filters':{'date_column':'date'}}
    actions = [('load_data',{'source':'upload:'+ticket.upload_id,'name':'independent'}),
               ('ask_user_question', {'question':'业务日是否按附件 date 列选择 2026-01-01？'}),
               ('transform_data', {'name':'independent','operation':'filter','save_as':'selected_day',
                                   'condition':"date >= '2026-01-01' and date <= '2026-01-01'"}),
               ('describe_dataset', {'name':'selected_day','sum_columns':['amount'],'record_count':False})]
    author = ReturnAuthor(question, actions, ('tool_search', *(name for name, _ in actions)),
                          [], select=None, statistic='sum')
    author.necessary_scope_proposal = {'results':[{'source_ref':'$original_message',
        'meaning':'按 date 列选 2026-01-01，合计 amount',
        'scope':{'datasets':['independent'],'metrics':['amount'],'quantity':'sum','parameters':parameters}}],
        'explicit_limit_refs':['$original_message']}
    captured = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author,captured)
    declare_review_original(loop,original=question)
    initial = list(loop.stream_turn(question))
    card, = [event for event in initial if event['type']=='suspended']
    assert not loop.context.analysis_state.accepted_answers
    resumed = list(loop.resume_turn_streaming(card['confirmation_id'],'confirm_scope',
        expected_version=card['version'],idempotency_key='confirm-upload-day'))
    (tmp_path/'confirmed-upload-restriction.json').write_text(json.dumps(
        {'sdk':captured,'initial':initial,'resumed':resumed},ensure_ascii=False),encoding='utf-8')
    assert not [event for event in resumed if event['type'] in {'error','suspended'}], resumed
    reference, = loop.context.analysis_state.accepted_answers
    answer = read_answer(loop.session_id, reference)
    outcome, = answer['requirement_outcomes']
    assert outcome['status']=='answered', answer['body']
    claims = {item['ref'] for item in answer['render_trace']
              if item['kind']=='claim' and item['disposition']=='accepted'}
    result, = [claim for claim in answer['source_snapshot']['claims'] if claim['id'] in claims]
    assert result['value']==200 and result['target']['source_scope']['parameters']==parameters


def _c14_shared_budget(engine, tmp_path, question, *, distinct_sources=False,
                       attachment_reference=False, heterogeneous=False, switch_attachment=False,
                       observe_oversized=None):
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.request_context import AUXILIARY_HISTORY_BYTES
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    state = loop.context.analysis_state
    originals = {}
    if distinct_sources:
        from tests.support.publication_inputs import load_original_input
        for index in range(1, 6):
            dataset = f'orders_{index}'
            path = tmp_path / f'{dataset}.csv'
            path.write_text(f'amount\n{index * 10}\n', encoding='utf-8')
            receipt, loaded = load_original_input(loop, path, dataset)
            assert receipt and loaded['status'] == 'loaded', loaded
    for index, name in enumerate('甲乙丙丁戊', 1):
        dataset = f'orders_{index}' if distinct_sources else 'orders'
        title = f'独立业务{name}方案' if distinct_sources else f'独立业务{name}'
        if heterogeneous:
            title = ('电商甲月报', '订阅乙复购', '渠道丙退款方案', '库存丁周报', '销售戊复盘')[index - 1]
        named_source = '本轮附件' if attachment_reference else dataset
        original = f'{title}，请计算 {named_source} 的实际记录数。' + '统一保留本项的记录数、源表和口径。'*70
        assert 3_300 <= len(original.encode()) <= 4_100
        actions = [('start_analysis', {'datasets': [dataset]}),
                   ('describe_dataset', {'name': dataset, 'record_count': True})]
        run(loop, ReturnAuthor(original, actions,
            ('start_analysis', 'describe_dataset'), [], statistic='rows'), requests, streaming=True)
        owner, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text']==original]
        originals[name] = (original, owner, deepcopy(state.accepted_answers[-1]))
    original, owner, reference = originals['丙']
    if switch_attachment:
        from tests.test_upload_object_binding import _single_business_publish, _single_business_upload

        replacement = ('把本轮附件载入 refund_current，将 orders_3 业务改用该附件，报告 amount 合计。'
                       + '合计应保留本次原始窗口、原始单位和实际来源。'*45)
        replacement_ref, replacement_answer = _single_business_publish(
            loop, _single_business_upload(loop, 100, 'refund-current.csv'), 100, user=replacement,
            alias='refund_current', previous_alias='orders_3')
        assert owner['source_data_identities'].keys() == {'refund_current'}
    if observe_oversized is not None:
        unrelated = '周报库存统计，计算 orders 的实际记录数。' + '保留盘点来源及实际口径。' * 450
        run(loop, ReturnAuthor(unrelated, [('start_analysis', {'datasets': ['orders']}), COUNT],
                               ('start_analysis', 'describe_dataset'), [], statistic='rows'),
            requests, streaming=True)
        oversized = state.accepted_answers[-1]['answer_id']
    offset = len(requests)
    # The named source is necessary context, even when the independent C14 vote denies calculation.
    run(loop, ReturnAuthor(question, [('continue_analysis', {})], ('continue_analysis',), [],
                           select=original), requests, streaming=True)
    dispatched = requests[offset:]
    assert any(m.get('content')==original for m in dispatched[0]['messages'] if m['role']=='user')
    candidate = next((r for r in document['prior_business'] if r['business_id']==owner['id']), None)
    assert candidate['request_id']==owner['source_message_ref'] and candidate['text']==original
    assert candidate['answer_ref']['answer_id']==reference['answer_id'] and candidate['answer_ref']['sha256']==reference['sha256']
    receipts = [r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(receipts)==5 + int(switch_attachment) + int(observe_oversized is not None)
    if observe_oversized is not None:
        pass
    if distinct_sources:
        names = {f'orders_{i}' for i in range(1, 6)}
        if switch_attachment:
            names.add('refund_current')
        assert {r['arguments']['name'] for r in receipts} == names
    if attachment_reference:
        assert 'orders_3' not in original
        identity = document['source_identities']['orders_3']
        assert candidate.get('source_identities') == {'orders_3': {
            key: identity[key] for key in ('version_id', 'fingerprint', 'role')}}
    if switch_attachment:
        matched = [row for row in document['prior_business'] if row['text'] == replacement]
        change, = matched
        assert change['business_id'] == owner['id']
        assert change['answer_ref']['answer_id'] == replacement_ref['answer_id']
        assert change['answer_ref']['sha256'] == replacement_ref['sha256']
        assert change['request_id'] != candidate['request_id']
        assert any(r['source_turn'] == change['request_id'] and r.get('request_root')
                   for r in replacement_answer['source_snapshot']['requirements'])


def test_many_valid_archives_keep_oldest_request_for_cold_consumers(engine, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from data_agent.agent.compact import CompactState, compact_history
    from data_agent.agent.request_context import _source
    from data_agent.session.history import branch_session, load_canonical_history
    from data_agent.session.public_messages import public_messages
    from data_agent.session.public_messages import _expanded_public_history
    from data_agent.web.agent_manager import AgentManager

    loop, _ = engine

    def turn(index):
        return [{'role': 'user', 'request_id': f'original-{index}', 'content': f'Question {index}.'},
                {'role': 'assistant', 'content': f'Answer {index}, original words. ' * 40}]
    client = SimpleNamespace(chat=lambda **kw: Response(text='Earlier context has exact archived originals.'))
    messages = turn(0)
    for index in range(1, 35):
        uncompressed = messages + turn(index)
        messages = compact_history(loop.session_id, client, uncompressed, CompactState())
        assert messages is not uncompressed, index
    loop.messages[:] = messages
    loop._auto_save()
    saved = load_canonical_history(loop.session_id)
    assert _source(saved, 'original-0') == 'Question 0.'
    assert any(m.get('request_id') == 'original-0' for m in public_messages(saved.messages, loop.session_id))
    archives=[]
    expanded=_expanded_public_history(saved.messages,loop.session_id,strict=True,archive_digests=archives)
    assert len(archives)==34 and any(m.get('request_id')=='original-0' for m in expanded)
    branch = branch_session(loop.session_id, 'continued archive history')
    assert branch['success'], branch
    child = load_canonical_history(branch['session_id'])
    inherited = public_messages(child.messages, branch['session_id'])
    assert any(m.get('content') == 'Question 0.' and m.get('inherited_from') == loop.session_id for m in inherited)
    requests = []
    next_input = '新的问题，什么是右偏分布？'
    author = ReturnAuthor(next_input, [], 'none',
        [{'purpose': 'knowledge', 'text': '右偏分布的右尾较长。'}])
    client = fixed_client(author, requests)

    def cold_turn():
        manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=lambda: client)
        cold = manager.get_or_create(session_id=loop.session_id)
        assert cold.messages[0]['canonical_transcript'] == messages[0]['canonical_transcript']
        declare_review_original(cold,original=next_input)
        return list(cold.stream_turn(next_input))

    with ThreadPoolExecutor(max_workers=1) as executor:
        events = executor.submit(cold_turn).result()
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    assert any(e['type'] == 'text_delta' for e in events)
    assert any(r['purpose'] == 'main' for r in requests)
    (tmp_path / 'long-archive-actual-sdk.json').write_text(json.dumps(requests, ensure_ascii=False), encoding='utf-8')


def test_capacity_fallback_carries_unmarked_correction_into_provider_history(engine):
    from types import SimpleNamespace
    from data_agent.agent.compact import CompactState, compact_history
    from data_agent.session.history import read_canonical_prefix

    loop, _ = engine
    correction = '改用十月作分母。'
    output = 'exact archived tool data row with context values and provenance\n' * 110_000
    # One byte-exact source under the existing per-archive limit, with enough
    # tokens that a summary request cannot fit the configured test endpoint.
    assert len(output.encode()) < 8_000_000
    messages = [
        {'role': 'user', 'request_id': 'original', 'content': '用九月分母。'},
        {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'old', 'type': 'function', 'function': {'name': 'read_file', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'old', 'content': output},
        {'role': 'user', 'request_id': 'correction', 'content': correction},
        {'role': 'assistant', 'content': '已收到。'},
        {'role': 'user', 'request_id': 'other', 'content': '解释偏度。'},
        {'role': 'assistant', 'content': '偏度用于描述不对称。'},
        {'role': 'user', 'request_id': 'last', 'content': '解释方差。'},
    ]
    def unexpected(**kw):
        pytest.fail('The oversized summarizer must not dispatch')
    from data_agent.config import get_config
    cfg = get_config()
    # A known local model budget makes the fallback deterministic.
    client = SimpleNamespace(model_id=cfg.model_id, max_tokens=128000, chat=unexpected)
    compacted = compact_history(loop.session_id, client, messages, CompactState())
    marker = compacted[0]
    assert '容量不足' in marker['content']
    exact = read_canonical_prefix(loop.session_id, marker['canonical_transcript'], marker)
    assert exact[2]['content'] == output and exact[3]['content'] == correction
    loop.messages[:] = compacted
    wire = loop._provider_messages()
    assert any(correction in m.get('content', '') and 'correction' in m['content'] for m in wire)
    assert [m['content'] for m in wire if m['role'] == 'user'] == ['解释偏度。', '解释方差。']


@pytest.mark.parametrize('independent_first', [True, False])
@pytest.mark.parametrize('batched', [True, False])
def test_mixed_businesses_bind_distinct_original_obligations(engine, tmp_path, independent_first, batched):
    from data_agent.llm.client import ToolCall
    from tests.test_upload_object_binding import _single_business_publish, _single_business_upload

    loop, _ = engine
    original = '渠道丙退款方案，请把本轮附件加载为 m06_promo，并报告 amount 合计。后续把这项业务简称为“小雪豹”。'
    _single_business_publish(loop, _single_business_upload(loop, 180, 'original.csv'),
                             180, initial=True, user=original)
    change = '请把 m06_promo 改用本轮附件 refund-current.csv，载入 refund_current，报告新版 amount 合计。'
    _single_business_publish(loop, _single_business_upload(loop, 300, 'refund-current.csv', dated=True),
                             300, user=change, alias='refund_current', previous_alias='m06_promo')
    ticket=_single_business_upload(loop, 400, 'independent.csv', dated=True)
    independent = '请计算本轮独立附件 independent.csv 的记录数。'
    continued = '沿用小雪豹那项的当前附件，补记录数。'
    question = independent + continued if independent_first else continued + '另' + independent
    business, = [req['id'] for req in loop.context.analysis_state.answer_requirements
                 if req.get('request_root') and req['original_text'] == original]
    local = [('load_data',{'source':'upload:'+ticket.upload_id,'name':'independent'}),
             ('describe_dataset', {'name':'independent','record_count':True,'sum_columns':[]})]
    proposal = {'kind':'measurement',
                   'source_ref':{'message_ref':'$original_message', 'start':question.index(continued),
                                 'end':question.index(continued)+len(continued)},
                   'scope':{'datasets':['refund_current'],'quantity':'rows'}}
    history = [('continue_analysis', {'task_id':business, 'obligations':[deepcopy(proposal)]}),
               ('describe_dataset', {'name':'refund_current','record_count':True,'sum_columns':[]})]

    ordered = local + history if independent_first else history + local
    rounds = [ordered] if batched else [[call] for call in ordered]

    class Author(ReturnAuthor):
        phase = 0

        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system and self.phase < len(rounds):
                actions = deepcopy(rounds[self.phase])
                view = json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                for name,args in actions:
                    if name == 'continue_analysis':
                        args['obligations'][0]['source_ref']['message_ref'] = view['request_source']['message_ref']
                offered={(tool.get('function') or tool)['name'] for tool in tools or []}
                if missing := {name for name,_ in actions} - offered:
                    return Response(tool_calls=[ToolCall('discover_mixed_methods','tool_search',{'keyword':' '.join(sorted(missing))})])
                self.phase += 1
                return Response(tool_calls=[ToolCall(f'mixed_{self.phase}_{i}', name, args)
                                            for i, (name,args) in enumerate(actions)])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    author = Author(question, [], ('load_data','start_analysis','continue_analysis','describe_dataset'), [],
                    select=original, statistic='rows')
    author.review_originals.update((original, change))
    declare_review_original(author, original=question, proposals=[proposal])
    before = len(loop.context.analysis_state.tool_receipts)
    sdk = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author,sdk)
    declare_review_original(loop,original=question)
    events = list(loop.stream_turn(question))
    current = loop._accepted_answer
    receipts = deepcopy(loop.context.analysis_state.tool_receipts[before:])
    accepted = {row['ref'] for row in (current or {}).get('render_trace', [])
                if row['kind']=='claim' and row['disposition']=='accepted'}
    values = {(c['target'].get('dataset'),c['value'])
              for c in (current or {}).get('source_snapshot',{}).get('claims',[]) if c['id'] in accepted}
    (tmp_path/'known-both-originals.json').write_text(json.dumps(
        {'question':question,'sdk':sdk,'events':events,'receipts':receipts,'answer':current,
         'expected':[['independent',2],['refund_current',2]],'observed':sorted(values)},
        ensure_ascii=False), encoding='utf-8')
    wire = json.loads(c14['messages'][-1]['content'])
    assert not wire.get('prior_reference_incomplete')
    assert any(row['business_id']==business and 'refund_current' in row.get('effective_source_identities',{})
               for row in wire['prior_business'])
    assert [row['name'] for row in wire['proposed_actions'].values()] == [name for name,_ in rounds[0]]
    assert values == {('independent',2),('refund_current',2)}
    from data_agent.agent.publication.answer_source import build_view
    view,_=build_view(current,'turn')
    assert {(row['target']['dataset'],view['answer_id']) for row in view['claims']
            if row['id'] in accepted} == {(name,current['answer_id']) for name,_ in values}
    root, = [row for row in loop.context.analysis_state.answer_requirements
             if row.get('request_root') and row['original_text']==question]
    assert root['business_requirement_id']==root['id']
    assert root['business_continuation']['owner_id']==business
    calls = {r['arguments']['name']:r for r in receipts if r['tool_name']=='describe_dataset'}
    assert set(calls)=={'independent','refund_current'}
    continuation, = [r for r in receipts if r['tool_name'] == 'continue_analysis']
    assert continuation['arguments']['task_id'] == business
    assert any(row['business_id']==business and row.get('effective_source_identities') == {
        name:{key:identity[key] for key in ('version_id','fingerprint','role')}
        for name,identity in calls['refund_current']['data_identities'].items()}
        for row in wire['prior_business'])
    assert all({d['requirement_id'] for d in r['execution_deliveries']}=={owner}
               for r, owner in ((calls['independent'],root['id']), (calls['refund_current'],business)))
    # C14 describes the first actual proposal round; later source-safe
    # operations continue under that same business scope.
    wire_describes = [row for row in wire['proposed_actions'].values() if row['name']=='describe_dataset']
    assert all(row['action']['arguments'].get('name') in {'independent','refund_current'}
               and row['action']['arguments'].get('record_count') is True for row in wire_describes)
    if not batched:
        assert [row['name'] for row in wire['proposed_actions'].values()] == [ordered[0][0]]
    # The actual receipt is canonicalized and owner-bound whether it ran
    # locally after the continuation or from the same C14.
    assert calls['refund_current']['arguments'] == {
        'name':'refund_current','record_count':True,'sum_columns':[]}


def test_standby_upload_does_not_authorize_analysis_discovery(engine, tmp_path):
    from tests.test_upload_object_binding import _single_business_upload

    loop, _ = engine
    _single_business_upload(loop, 400, 'standby.csv', dated=True)
    question = '只解释均值和中位数的区别。standby.csv 仅作备用，不读取附件。'
    author = ReturnAuthor(question, [('tool_search', {'keyword':'describe_dataset'})], (),
        [{'purpose':'knowledge','text':'均值受极端值影响。中位数按排序位置取中心。'}], select=None)
    sdk = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author,sdk)
    state = loop.context.analysis_state
    before = len(state.tool_receipts)
    declare_review_original(loop,original=question)
    events = list(loop.stream_turn(question))
    (tmp_path/'standby-discovery-originals.json').write_text(json.dumps(
        {'sdk':sdk,'events':events},ensure_ascii=False),encoding='utf-8')
    # A standby attachment grants no tool authority. Tool discovery is
    # metadata-only and needs no C14; no data read or computation may run.
    assert all(r['tool_name']=='tool_search' for r in state.tool_receipts[before:])
    assert loop._accepted_answer and '中位数按排序位置取中心' in loop._accepted_answer['body']


@pytest.mark.parametrize('case', ['requested', 'chinese-date', 'sibling-omitted', 'standby-scoped', 'standby-batch',
                                  'standby-load', 'standby-equivalent-load', 'standby-equivalent-compute',
                                  'standby-reference-only'])
def test_reviewed_r43_original_and_action_boundary(engine, tmp_path, case):
    from data_agent.llm.client import Response, ToolCall
    from tests.test_upload_object_binding import _single_business_upload

    loop, _ = engine
    ticket=_single_business_upload(loop, 400, 'independent.csv', dated=True)
    base = '请计算本轮独立附件 independent.csv 的 amount 合计。'
    dataset = 'independent'
    if case == 'standby-load':
        question = '请计算当前 orders 的 amount 合计。另附 independent.csv，仅作备用。'
        start = {'datasets': [dataset]}
    elif case == 'standby-reference-only':
        question = '请计算另一个来源的 amount 合计。\n分析文件: independent.csv'
        start = {'datasets': [dataset], 'obligations': [{'dataset': dataset,
            'source_text': '请计算另一个来源的 amount 合计。'}]}
    elif case.startswith('standby-equivalent'):
        question = '请计算当前 orders 的 amount 合计。independent.csv 只作备用，不要读取或计算。'
        start = {'datasets': [dataset], 'obligations': [{'dataset': dataset,
            'source_text': 'independent.csv 只作备用，不要读取或计算。'}]}
    elif case.startswith('standby-'):
        original_uploads = loop._current_uploads['uploads']
        _single_business_upload(loop, 700, 'spare.csv', dated=True)
        loop._current_uploads['uploads'] = original_uploads + loop._current_uploads['uploads']
        question = '请计算本轮独立附件 independent.csv 在 2026-01-01 当天的 amount 合计。'
        start = {'datasets': ['spare'] if case == 'standby-batch' else ['independent', 'spare']}
        dataset = 'spare'
    else:
        remainder = {'chinese-date': '只统计 2026 年 1 月 1 日的记录。',
                     'sibling-omitted': '另请给出同一附件的记录数。'}.get(case, '')
        question = base + remainder
        start = {'datasets': ['independent'], 'obligations': [{
            'dataset': 'independent', 'source_text': base}]}
    actions = [
        ('start_analysis', start),
        ('describe_dataset', {'name': dataset, 'sum_columns': ['amount'], 'record_count': False}),
    ]
    if case in {'requested','sibling-omitted'}:
        actions.insert(0,('load_data',{'source':'upload:'+ticket.upload_id,'name':'independent'}))
    if case.endswith('-load'):
        upload, = loop._current_uploads['uploads']
        actions = [('load_data', {'source': 'upload:' + upload['upload_id'], 'name': 'standby_alias'})]

    class Author(ReturnAuthor):
        def review_live(self, view):
            result = super().review_live(view)
            if case == 'sibling-omitted':
                return original_request_gap(result, view, question, '同一附件的记录数未交付。')
            return result

        def chat(self, messages, system='', tools=None, **kwargs):
            if case in {'standby-batch', 'standby-load', 'standby-equivalent-load', 'standby-equivalent-compute',
                        'standby-reference-only'} and '</accepted_answer_contract>\n' in system and self.actions:
                batch, self.actions = self.actions, []
                return Response(tool_calls=[ToolCall('reviewed_' + str(i), name, args)
                                            for i, (name, args) in enumerate(batch)])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    author = Author(question, actions, ('start_analysis', 'describe_dataset', 'load_data'), [], select=None, statistic='sum')
    author.expected_result_available = case in {'requested', 'sibling-omitted'}
    before = len(loop.context.analysis_state.tool_receipts)
    sdk = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author, sdk)
    declare_review_original(loop,original=question)
    events = list(loop.stream_turn(question))
    state = loop.context.analysis_state
    root, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text'] == question]
    receipts = state.tool_receipts[before:]
    answer = loop._accepted_answer
    (tmp_path/'r43-review-replay.json').write_text(json.dumps({
        'question': question, 'sdk': sdk, 'events': events, 'root': root,
        'receipts': receipts, 'answer': answer}, ensure_ascii=False), encoding='utf-8')
    assert answer is not None
    outcome, = [row for row in answer['requirement_outcomes'] if row['requirement_id'] == root['id']]
    assert (outcome['status'] == 'answered') == (case == 'requested')
    refs = {row['ref'] for row in answer['render_trace']
            if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
    values = {(c['target']['dataset'], c['target'].get('statistic'), c['value'])
              for c in answer['source_snapshot']['claims'] if c['id'] in refs}
    if case == 'requested':
        assert values == {('independent', 'sum', 400)}
        assert sum(row['tool_name'] == 'describe_dataset' for row in receipts) == 1
    elif case == 'sibling-omitted':
        assert values == {('independent', 'sum', 400)}
        assert '记录数' in answer['body']
        assert not any(row['arguments'].get('record_count') for row in receipts)
    elif case == 'chinese-date':
        assert not values and not any(r['tool_name'] == 'describe_dataset' for r in receipts)
        assert '2026 年 1 月 1 日' in answer['body']
    elif case.endswith('-load'):
        # A standby load is not an original input action; it is rejected at
        # admission and never consumes the request's C14.
        assert not receipts and not values
        assert not loop.context.workspace._publication_dataset_exists('standby_alias')
    elif case in {'standby-equivalent-compute', 'standby-reference-only'}:
        assert not receipts and not values
        public=json.loads(c14['messages'][-1]['content'])
        assert public['current_request']['text']==question
    else:
        assert not values
        assert not any(r['tool_name'] == 'describe_dataset' or 'spare' in r['arguments'].get('datasets', [])
                       for r in receipts)
        assert '2026-01-01' in answer['body']


@pytest.mark.parametrize('case', [
    'standby', 'other-source', 'one-slot', 'changed-arguments', 'changed-source', 'changed-before-c14',
])
def test_fit_upload_requires_exact_registration_and_method_permission(engine, tmp_path, monkeypatch, case):
    from data_agent.llm.client import ToolCall
    from tests.test_upload_object_binding import _single_business_upload

    loop, _ = engine
    ticket=_single_business_upload(loop, 400, 'independent.csv', dated=True)
    question = {
        'standby':'不要使用附件，independent.csv 只作备用。',
        'other-source':'请用现有 orders 的数据拟合，附件只作备用。',
    }.get(case, '请按日期拟合 amount 并报告拟合度。') + '\n分析文件: independent.csv'
    start = ('start_analysis', {'datasets':['independent']})
    fit = ('curve_fitting', {'name':'independent', 'x_col':'date', 'y_col':'amount'})
    proposed_fit = fit
    batches = [[('load_data',{'source':'upload:'+ticket.upload_id,'name':'independent'}), start, proposed_fit]]
    sdk = []

    class FitAuthor(ReturnAuthor):
        def chat(self, messages, system='', tools=None, **kwargs):
            if '</accepted_answer_contract>\n' in system and batches:
                offered = {(tool.get('function') or tool)['name'] for tool in tools or []}
                if missing := {name for name, _ in batches[-1]} - offered:
                    return Response(tool_calls=[ToolCall('discover_fit','tool_search',{'keyword':' '.join(sorted(missing))})])
                batch = batches.pop()
                return Response(tool_calls=[ToolCall(f'fit_{i}', name, args)
                                            for i, (name, args) in enumerate(batch)])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    author = FitAuthor(question, [], (), [{'purpose':'limitation','text':'本轮没有可交付的拟合。'}], select=None)
    if case == 'changed-arguments':
        # Mutate after the actual C14, so a different first ready proposal
        # cannot be mistaken for reuse of an earlier permission.
        original_dispatch = loop._invoke_tool
        def change_arguments_before_fit(call, *args, **kwargs):
            if call.name == 'curve_fitting':
                changed = dict(call.arguments, scenario_points=[30])
                call = ToolCall(call.id, call.name, changed,
                                raw_arguments=json.dumps(changed, ensure_ascii=False))
            return original_dispatch(call, *args, **kwargs)
        monkeypatch.setattr(loop, '_invoke_tool', change_arguments_before_fit)
    if case == 'changed-source':
        import pandas as pd

        original_dispatch = loop._invoke_tool

        def replace_source_before_fit(call, *args, **kwargs):
            if call.name == 'curve_fitting':
                workspace = loop.context.workspace
                old = workspace._publication_data_identity('independent')
                from tests.support.source_units import external_source_write
                external_source_write(loop,'independent', pd.DataFrame({'date':['2026-01-01', '2026-01-02'], 'amount':[5, 6]}), restore=True)
                assert workspace._publication_data_identity('independent') != old
            return original_dispatch(call, *args, **kwargs)

        monkeypatch.setattr(loop, '_invoke_tool', replace_source_before_fit)
    loop.client = loop.auxiliary_llm_client = fixed_client(author, sdk)
    events = []
    declare_review_original(loop,original=question)
    for event in loop.stream_turn(question):
        events.append(event)
        if case == 'changed-before-c14' and event['type'] == 'llm_call_start':
            import pandas as pd

            workspace = loop.context.workspace
            original = workspace._publication_data_identity('independent')
            from tests.support.source_units import external_source_write
            external_source_write(loop,'independent', pd.DataFrame({'date':['2026-01-01','2026-01-02'], 'amount':[5,6]}), restore=True)
            assert workspace._publication_data_identity('independent') != original
    state = loop.context.analysis_state
    receipts = [r for r in state.tool_receipts if r['tool_name'] in {'start_analysis','curve_fitting'}]
    answer = loop._accepted_answer
    (tmp_path/'fit-action-boundary.json').write_text(json.dumps({
        'sdk':sdk, 'events':events, 'receipts':receipts, 'answer':answer,
    }, ensure_ascii=False), encoding='utf-8')
    if case == 'changed-before-c14':
        assert any(e.get('code') == 'stale_request_source' for e in events), events
        assert not receipts
        return
    if case in {'standby', 'other-source'}:
        # The original C14 scope is still consumed once; actual unauthorized
        # source reads and calculations never execute.
        assert not receipts
        assert answer and '拟合' in answer['body']
        return
    doc = json.loads(c14['messages'][-1]['content'])
    assert 'attachment_analysis' not in doc
    assert {action['name'] for action in doc['proposed_actions'].values()} == {'load_data','start_analysis', 'curve_fitting'}
    fit_action, = [action['action']['arguments'] for action in doc['proposed_actions'].values()
                   if action['name'] == 'curve_fitting']
    assert fit_action['name'] == 'independent'
    assert all(r['tool_name'] != 'curve_fitting' for r in receipts)
    assert all(r['tool_name']=='start_analysis' and r['arguments']['datasets']==['independent'] for r in receipts)
    assert any(e['type']=='tool_issue' and e['name']=='curve_fitting' for e in events), events
    if case == 'changed-source':
        assert any(e['type'] == 'tool_issue' and e['name'] == 'curve_fitting'
                   and e['issue']['code'] == 'stale_request_source'
                   for e in events), events
    assert not answer or not any(c['target'].get('tool') == 'curve_fitting'
                                 for c in answer['source_snapshot']['claims'])


@pytest.mark.parametrize('mode', ['same-batch', 'split', 'changed-metric', 'changed-object', 'unbound-attachment'])
def test_original_closed_measurement_is_independent_of_action_round(engine, tmp_path, mode, monkeypatch):
    from data_agent.llm.client import ToolCall
    from tests.test_native_business_contracts import seed
    from tests.test_upload_object_binding import _single_business_upload
    loop, _ = engine
    seed(loop)
    _single_business_upload(loop, 400, 'independent.csv', dated=True)
    question = '请单独计算现有 orders 表的 amount 合计。'
    if mode == 'unbound-attachment':
        question += 'independent.csv 只作备用，不要读取或计算。'
    measure = {'name': 'orders', 'sum_columns': ['amount']}
    if mode == 'changed-metric':
        measure = {'name': 'orders', 'record_count': True}
    elif mode == 'changed-object':
        measure['name'] = 'independent'
    actions = [ToolCall('preview', 'preview_data', {'name': 'orders', 'n': 3}), ToolCall('compute', 'describe_dataset', measure)]
    rounds = [actions] if mode == 'same-batch' else [[action] for action in actions]
    previews = []

    class Author(ReturnAuthor):

        def chat(self, messages, system='', **kwargs):
            if '</accepted_answer_contract>\n' in system and rounds:
                return Response(tool_calls=rounds.pop(0))
            response = super().chat(messages, system=system, **kwargs)
            if any((call.name == 'submit_answer' for call in response.tool_calls)):
                from data_agent.agent.publication import presentation_scope
                from data_agent.agent.request_context import current_request_root

                def refuse_consumer_selection(*args, **kwargs):
                    pytest.fail('Current body must consume the existing publication selection.')
                state = loop.context.analysis_state
                with monkeypatch.context() as patch:
                    patch.setattr(presentation_scope, 'presentation_products', refuse_consumer_selection)
                    previews.extend(current_request_products(_product_context(), current_request_root(state, loop.messages)))
            return response
    sdk = []
    author = Author(question, [], ('preview_data', 'describe_dataset'), [], select=None, statistic='sum')
    loop.client = loop.auxiliary_llm_client = fixed_client(author, sdk)
    declare_review_original(loop, original=question)
    events = list(loop.stream_turn(question))
    state, answer = (loop.context.analysis_state, loop._accepted_answer)
    receipts = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
    refs = {row['ref'] for row in answer['render_trace'] if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
    values = {(c['target']['dataset'], c['value']) for c in answer['source_snapshot']['claims'] if c['id'] in refs and c['target'].get('tool') == 'describe_dataset'}
    (tmp_path / 'original-action-rounds.json').write_text(json.dumps(dict(question=question, sdk=sdk, events=events, receipts=receipts, answer=answer), ensure_ascii=False), encoding='utf-8')
    if mode in {'changed-metric', 'changed-object'}:
        assert not receipts and (not values)
        assert any((e.get('issue', {}).get('code') == 'execution_not_authorized' for e in events))
    else:
        assert len(receipts) == 1 and values == {('orders', 180)}
        assert previews==[], 'Optional unselected products have no host-default inline owner.'
        assert '180' in answer['body'] and '记录数：12' not in answer['body']


@pytest.mark.parametrize('select_optional,permit_optional', [(False, True), (True, True), (True, False)])
def test_history_selection_uses_exact_members_not_cumulative_keywords(engine, tmp_path, select_optional, permit_optional):
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.renderer import accepted_render_rows
    from data_agent.agent.publication.turns import TERMINAL_CHANNEL

    loop, _ = engine
    seed(loop)
    sdk = []
    first = run(loop, ReturnAuthor(A, [('start_analysis', {'datasets': ['orders']}), COUNT],
                ('start_analysis', 'describe_dataset'), [], statistic='rows'), sdk, streaming=True)
    first_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    second = run(loop, ReturnAuthor(C, [('continue_analysis', {}), SUM],
                 ('continue_analysis', 'describe_dataset'), [], statistic='sum'), sdk, streaming=True)
    second_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    def published(answer, statistic):
        visible = {row['ref'] for row in accepted_render_rows(answer, {'claim'}, visible=True)}
        return next(claim for claim in answer['source_snapshot']['claims']
                    if claim['id'] in visible and claim['target'].get('statistic') == statistic)
    rows, total = published(first, 'rows'), published(second, 'sum')
    assert rows['value'] == 12 and total['value'] == 180
    original = '沿用已发布的 amount 合计；可附上原记录数，保原范围和方法，不重算。'
    default = {'answer_ref': second_ref['answer_id'], 'product_refs': [total['id']]}

    class Author(ReturnAuthor):
        def __init__(self):
            super().__init__(original, [('continue_analysis', {'readback': deepcopy(default)})], ('continue_analysis',), [], statistic='sum')
            if permit_optional:
                self.readback_permissions.append({'answer_ref': first_ref['answer_id'], 'product_refs': [rows['id']]})
            self.offered = []
            self.presentation_position = None

        def chat(self, messages, system='', tools=None, **kwargs):
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1]) if '</accepted_answer_contract>\n' in system else None
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            for call in response.tool_calls:
                if call.name != TERMINAL_CHANNEL:
                    continue
                self.offered = deepcopy(model_product_slots(view))
                optional = [slot for slot, row in self.offered.items() if row['ref'] == rows['id']]
                assert bool(optional) == permit_optional
                assert all(not self.offered[slot]['included_by_default'] for slot in optional)
                mandatory = [row for row in self.offered.values() if row['ref'] == total['id']]
                assert mandatory and all(row['included_by_default'] for row in mandatory)
                call.arguments['products'] = optional if select_optional else []
                if select_optional and optional:
                    positions = expand_presentation_slots(view)
                    matches = [position for position in positions
                               if position['owner'] == {'kind': 'claim', 'ref': rows['id']}
                               and position['role'] == 'column_label' and position['path'] == ['label']]
                    assert len(matches) == 1
                    position = matches[0]
                    self.presentation_position = position['slot']
                    from data_agent.agent.publication.contracts import encode
                    self.review_presentations.add(encode({'owner': position['owner'], 'path': position['path'],
                        'role': position['role'], 'text': 'Metric'}))
                    call.arguments['presentation'] = [{'slot': position['slot'], 'text': 'Metric'}]
                call.raw_arguments = json.dumps(call.arguments, ensure_ascii=False)
            return response

    author = Author()
    before = len(loop.context.analysis_state.tool_receipts)
    offset = len(sdk)
    combined = run(loop, author, sdk, streaming=True)
    fresh = loop.context.analysis_state.tool_receipts[before:]
    assert [receipt['tool_name'] for receipt in fresh if receipt['tool_name'] != 'tool_search'] == ['continue_analysis']
    visible = {row['ref'] for row in accepted_render_rows(combined, {'claim'}, visible=True)}
    assert total['id'] in visible
    if select_optional and permit_optional:
        assert author.presentation_position is not None and 'Metric' in combined['body']
    assert (rows['id'] in visible) == (select_optional and permit_optional)
    links = {row['answer_ref']['answer_id'] for row in accepted_render_rows(combined, {'continuation'}, visible=True)}
    assert second_ref['answer_id'] in links
    assert (first_ref['answer_id'] in links) == (select_optional and permit_optional)
    assert read_answer(loop.session_id, first_ref) == first
    assert read_answer(loop.session_id, second_ref) == second
    combined_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    assert read_answer(loop.session_id, combined_ref)['body'] == combined['body']
    assert read_answer(loop.session_id, combined_ref)['render_trace'] == combined['render_trace']
    from data_agent.agent.publication.answer_source import _baseline_expected_views
    frozen = _baseline_expected_views(loop, combined_ref, answer=read_answer(loop.session_id, combined_ref))
    assert total['id'] in frozen['claim']
    assert (rows['id'] in frozen['claim']) == (select_optional and permit_optional)
    (tmp_path / 'exact-multiple-answer-members.json').write_text(json.dumps({
        'sdk': sdk[offset:], 'originals': [first_ref, second_ref], 'answer': combined,
        'expected': {'default_sum': 180, 'optional_rows': 12, 'selected': select_optional and permit_optional}},
        ensure_ascii=False), encoding='utf-8')

from data_agent.agent.publication.products import current_request_products
from data_agent.agent.context import get_current_context as _product_context
