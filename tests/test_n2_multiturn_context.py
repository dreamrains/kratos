"""Capture ordinary and corrective input at the SDK boundary."""
from copy import deepcopy
import json

import pytest

from data_agent.agent.publication.turns import answer_request_text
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
                         terminal_content=content, authorization_permissions=permitted)
        self.bind_new_business = False
        self.original = original
        self.select = select
        self.statistic = statistic or {A: 'rows', C: 'sum'}.get(original)

    def chat(self, messages, system='', tools=None, **kwargs):
        if '</accepted_answer_contract>\n' in system:
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            assert answer_request_text(view) == self.original
            if self.select and self.actions and self.actions[0][0] == 'continue_analysis':
                tasks = view['business_tasks']['tasks']
                selected, = [task for task in tasks if task['original_text'] == self.select]
                self.actions[0][1]['task_id'] = selected['id']
        result = super().chat(messages, system=system, tools=tools, **kwargs)
        for call in result.tool_calls:
            if call.name == 'submit_authorization' and self.select:
                doc = json.loads(messages[-1]['content'])
                if doc.get('history_selection'):
                    from data_agent.agent.publication.contracts import digest

                    rows = [row for row in doc['prior_business'] if row.get('text') == self.select
                            or row.get('text_excerpt', {}).get('sha256') == digest(self.select)]
                    if len(rows) == 1:
                        call.arguments['history_business_id'] = rows[0]['business_id']
                        call.raw_arguments = json.dumps(call.arguments, ensure_ascii=False)
            if call.name == 'describe_dataset':
                result.reasoning_content = REASONING
            if call.name == 'submit_answer' and self.statistic:
                call.arguments['products'] = [slot for slot, row in view['product_slots'].items()
                                              if row.get('target', {}).get('statistic') == self.statistic]
        return result


class UnresolvedReferenceAuthor(ReturnAuthor):
    """Propose a wrong continuation despite an incomplete C14 history."""
    def __init__(self, original, other, *, independent=None):
        actions = [('start_analysis', {'datasets':[independent]}),
                   ('describe_dataset', {'name':independent, 'record_count':True})] if independent else []
        super().__init__(original, actions, ('continue_analysis','describe_dataset'),
            [{'purpose':'limitation','text':'所指的历史业务尚未确认，本轮未计算该业务的记录数。'}],
            statistic='rows')
        self.other = other
        self.discover = bool(independent)
        self.attempted = False
        self.untrusted_measurements = []
        self.attempt_historical = True

    def chat(self, messages, system='', tools=None, **kwargs):
        from data_agent.llm.client import ToolCall

        if '</accepted_answer_contract>\n' in system:
            if self.discover:
                self.discover = False
                return Response(tool_calls=[ToolCall('search_continuation','tool_search',{'keyword':'continue_analysis'})])
            if not self.attempted:
                self.attempted = True
                view = json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                calls = []
                if self.attempt_historical:
                    other, = [task for task in view['business_tasks']['tasks'] if task['original_text']==self.other]
                    calls.extend([
                        ToolCall('wrong_business','continue_analysis',{'task_id':other['id']}),
                        ToolCall('wrong_measurement','describe_dataset',{'name':'refund_other','record_count':True}),
                    ])
                calls.extend(ToolCall(f'untrusted_{i}', name, args)
                             for i, (name, args) in enumerate(self.untrusted_measurements))
                return Response(tool_calls=calls)
        return super().chat(messages, system=system, tools=tools, **kwargs)


def fixed_client(author, requests, *, model_id='private/context-test'):
    transport = _sdk_transport(author)

    def capture(**kwargs):
        requests.append({'purpose': _request_purpose.get(), **deepcopy({
            key: value for key, value in kwargs.items() if key not in {'api_key', 'api_base'}
        })})
        return transport(**kwargs)

    return LLMClient(model_id=model_id, max_tokens=65536, transport=capture, request_policy=ONE_SHOT)


def run(loop, author, requests, *, streaming):
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    if streaming:
        events = list(loop.stream_turn(author.original))
        assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    else:
        loop.run_turn_structured(author.original)
    assert loop._accepted_answer is not None, loop.messages[-3:]
    return deepcopy(loop._accepted_answer)


@pytest.mark.parametrize('streaming', [False, True])
def test_sdk_context_returns_to_exact_task_and_allows_new_measurement(engine, tmp_path, streaming):
    from data_agent.agent.publication.runtime import read_answer

    loop, _ = engine
    from tests.test_native_business_contracts import seed
    seed(loop)
    requests = []
    original = run(loop, ReturnAuthor(A, [
        ('start_analysis', {'datasets': ['orders']}),
        ('describe_dataset', {'name': 'orders', 'record_count': True}),
    ], ('start_analysis', 'describe_dataset'), []), requests, streaming=streaming)
    ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    assert any(c['value'] == 12 for c in original['source_snapshot']['claims'])
    receipt_count = len(loop.context.analysis_state.tool_receipts)
    knowledge = run(loop, ReturnAuthor(B, [], 'none', [
        {'purpose': 'knowledge', 'text': '右偏分布的右尾较长，少数较大的值把右侧尾部拉长。'},
    ]), requests, streaming=streaming)
    assert len(loop.context.analysis_state.tool_receipts) == receipt_count
    assert not knowledge['source_snapshot']['claims']
    assert [r['source_request'] for r in knowledge['source_snapshot']['requirements']] == [B]
    returned = run(loop, ReturnAuthor(C, [
        ('continue_analysis', {}),
        COUNT,
        SUM,
    ], ('continue_analysis', 'describe_dataset'), []), requests, streaming=streaming)
    assert read_answer(loop.session_id, ref) == original
    assert any(c['value'] == 180 and c['target'].get('statistic') == 'sum'
               for c in returned['source_snapshot']['claims'])
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert len(receipts) == 2 and receipts[0]['arguments']['record_count']
    assert any('calculation_already_delivered' in m.get('content', '') for m in loop.messages if m.get('role') == 'tool')
    assert receipts[1]['arguments']['sum_columns'] == ['amount']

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
    assert all(r['purpose'] in {'execution_authorization', 'main', 'publication_review'} for r in requests)
    (tmp_path / 'actual-sdk.json').write_text(json.dumps(requests, ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize('same_business', [True, False])
def test_sdk_same_calculation_from_a_followup_is_reused_only_by_its_business(engine, tmp_path, same_business):
    from data_agent.agent.publication.runtime import read_answer
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    def publish(original, actions, statistic, select=A):
        return run(loop, ReturnAuthor(original, actions, ('start_analysis', 'continue_analysis', 'describe_dataset'),
                                      [], select=select, statistic=statistic), requests, streaming=True)

    publish(A, [('start_analysis', {'datasets': ['orders']}), COUNT], 'rows')
    published = publish(C, [('continue_analysis', {}), SUM], 'sum')
    state = loop.context.analysis_state
    ref = deepcopy(state.accepted_answers[-1])
    receipts = [r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(receipts)==2 and receipts[0]['request_requirement_id']!=receipts[1]['request_requirement_id']
    old_sum, = [c for c in published['source_snapshot']['claims'] if c['target'].get('statistic')=='sum'
                and any(b['receipt_id']==receipts[1]['id'] for b in c['basis_refs'])]
    assert old_sum['value']==180 and old_sum['basis_refs'][0]['receipt_id']==receipts[1]['id']
    assert any(t.get('ref')==old_sum['id'] and t['disposition']=='accepted' and t.get('rendered_text')
               for t in published['render_trace'])
    if same_business:
        text = '沿用已发布的 amount 合计。'
        answer = publish(text, [('continue_analysis', {}), SUM], 'sum')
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
        assert any('calculation_already_delivered' in m.get('content', '') for m in loop.messages if m['role']=='tool')
        readback, = [t for t in answer['render_trace'] if t['kind']=='continuation']
        assert readback['answer_ref']==ref
    else:
        assert len(results)==2 and results[1]['id']!=receipts[1]['id']
        assert any(c['value']==180 and any(b['receipt_id']==results[1]['id'] for b in c['basis_refs'])
                   for c in answer['source_snapshot']['claims'])
    assert read_answer(loop.session_id, ref)==published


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
            document = json.loads(messages[-1]['content'])
            assert document['focus'] == correction
            assert document['messages'][2]['content'] == full
            assert 'reasoning_content' not in document['messages'][1]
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
    from data_agent.agent.publication.runtime import read_answer
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    start = ('start_analysis', {'datasets': ['orders']})
    for question, action, statistic in [(A, COUNT, 'rows'), (AMOUNT, SUM, 'sum')]:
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
    receipts = [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']

    follow = '继续那个结果。' if ambiguous else '继续前面的记录数。'
    author = ReturnAuthor(follow, [('continue_analysis', {})], ('continue_analysis',), [],
                          select=None if ambiguous else A)
    offset = len(requests)
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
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
    else:
        assert not [e for e in events if e['type'] == 'suspended']
        answer = read_answer(loop.session_id, state.accepted_answers[-1])
        delivery, = [row for row in answer['render_trace'] if row['kind'] == 'continuation']
        assert delivery['answer_ref'] == older
        audit, = [r for r in requests[offset:] if r['purpose'] == 'publication_review']
        audited, = json.loads(audit['messages'][-1]['content'])['historical_delivery']
        assert audited['answer_id'] == older['answer_id'] and audited['products']
    assert [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'] == receipts
    (tmp_path / 'c05-actual-sdk.json').write_text(json.dumps(requests[offset:], ensure_ascii=False), encoding='utf-8')



@pytest.mark.parametrize('interlude', [False, True], ids=['direct', 'after-knowledge'])
def test_confirmation_readback_keeps_exact_followup_answer(engine, tmp_path, interlude):
    from data_agent.agent.publication.runtime import read_answer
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
    follow = '沿用这个业务已经发布的 amount 合计。'
    author = ReturnAuthor(follow, [('continue_analysis', {}), SUM],
                          ('tool_search', 'continue_analysis', 'describe_dataset'), [], select=None, statistic='sum')
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    card, = [e for e in loop.stream_turn(follow) if e['type'] == 'suspended']
    assert {option['label'] for option in card['options']} == {A, AMOUNT}
    if interlude:
        run(loop, ReturnAuthor(B, [], 'none', [{'purpose': 'knowledge', 'text': '右偏分布的尾部向较大的取值延伸。'}]), requests, streaming=True)
    offset = len(requests)
    author.actions.insert(0, ('continue_analysis', {}))
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    events = list(loop.resume_turn_streaming(card['confirmation_id'], owner['id'],
                  expected_version=card['version'], idempotency_key='read-exact-sum'))
    assert not [e for e in events if e['type'] in {'error', 'suspended'}], events
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    audit, = [r for r in requests[offset:] if r['purpose'] == 'publication_review']
    delivery, = json.loads(audit['messages'][-1]['content'])['historical_delivery']
    links = [row['answer_ref'] for row in answer['render_trace'] if row['kind'] == 'continuation']
    (tmp_path / 'confirmed-readback.json').write_text(json.dumps({
        'card': card, 'requests': requests, 'expected': sum_ref, 'answer': answer},
        ensure_ascii=False), encoding='utf-8')
    assert not [r for r in requests[offset:] if r['purpose'] == 'execution_authorization']
    assert len([r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'
                and r['arguments'].get('sum_columns')]) == 1
    assert delivery['answer_id'] == sum_ref['answer_id'] != count_ref['answer_id']
    assert links == [sum_ref]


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
    store = loop._confirmation_runtime()._store(loop.session_id)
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


def test_c14_has_exact_old_business_and_answer_beyond_eight_intervening_turns(engine, tmp_path):
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    run(loop, ReturnAuthor(A, [('start_analysis', {'datasets': ['orders']}), COUNT],
        ('start_analysis', 'describe_dataset'), []), requests, streaming=True)
    state = loop.context.analysis_state
    original, = state.accepted_answers
    a_root, = [r for r in state.answer_requirements if r.get('request_root')]
    for i in range(8):
        question = f'独立概念问答 {i}，什么是右偏分布？'
        run(loop, ReturnAuthor(question, [], 'none',
            [{'purpose': 'knowledge', 'text': '右偏分布的右尾较长。'}]), requests, streaming=True)
    offset = len(requests)
    run(loop, ReturnAuthor(C, [('continue_analysis', {}), SUM],
        ('continue_analysis', 'describe_dataset'), []), requests, streaming=True)
    new_requests = requests[offset:]
    authorization, = [r for r in new_requests if r['purpose'] == 'execution_authorization']
    document = json.loads(authorization['messages'][-1]['content'])
    candidate, = document['prior_business']
    assert candidate['business_id'] == a_root['id']
    assert candidate['request_id'] == a_root['source_message_ref'] and candidate['text'] == A
    assert candidate['answer_ref']['answer_id'] == original['answer_id']
    assert candidate['answer_ref']['sha256'] == original['sha256']
    assert len(document['prior_requests']) == 8
    assert all(row['request_id'] != candidate['request_id'] for row in document['prior_requests'])
    assert new_requests[0] is authorization and new_requests[1]['purpose'] == 'main'
    (tmp_path / 'c14-actual-sdk.json').write_text(json.dumps(new_requests, ensure_ascii=False), encoding='utf-8')


def test_c14_prioritizes_named_business_under_shared_history_budget(engine, tmp_path):
    _c14_shared_budget(engine, tmp_path, '回到独立业务丙，按它的原始口径，补算 amount 总额。')


def test_c14_prioritizes_short_title_reference_under_shared_history_budget(engine, tmp_path):
    _c14_shared_budget(engine, tmp_path, '丙那项，再补算 amount 总额。')


@pytest.mark.parametrize('question', [
    '丙那项，仍按原口径补 amount 合计。',
    '回到独立业务丙方案，仍按原口径补 amount 合计。',
], ids=['short', 'full-title'])
def test_c14_prioritizes_middle_label_across_distinct_sources(engine, tmp_path, question):
    _c14_shared_budget(engine, tmp_path, question, distinct_sources=True)


@pytest.mark.parametrize('heterogeneous', [True, False], ids=['different-titles', 'parallel-titles'])
def test_c14_short_reference_retains_the_original_attached_source(engine, tmp_path, heterogeneous):
    _c14_shared_budget(engine, tmp_path, '丙那项，仍按原口径补记录数。', distinct_sources=True,
                       attachment_reference=True, heterogeneous=heterogeneous)


def test_c14_keeps_referenced_business_and_effective_attachment_together(engine, tmp_path):
    _c14_shared_budget(engine, tmp_path, '丙那项，沿用当前附件，补记录数。', distinct_sources=True,
                       attachment_reference=True, heterogeneous=True, switch_attachment=True)


@pytest.mark.parametrize(('padding', 'amendment_padding'), [(2, 0), (167, 0), (178, 0), (178, 178)],
                         ids=['short', '11116-bytes', '11842-bytes', 'both-long'])
def test_c14_packs_original_and_effective_source_change_as_one_business(engine, tmp_path, padding, amendment_padding):
    from data_agent.agent.publication.contracts import digest, encode
    from data_agent.agent.publication.turns import AUXILIARY_HISTORY_BYTES
    from tests.test_upload_object_binding import _single_business_publish, _single_business_upload

    loop, _ = engine
    original = ('渠道丙退款方案，请将本轮附件加载为 m06_promo，并报告 amount 原合计。\n'
                + '退款方案需保留来源、窗口、单位和原统计口径。' * padding)
    amendment = ('请把 m06_promo 改用本轮附件 refund-current.csv，载入 refund_current，报告新版 amount 合计。'
                 + '保留本次换源条件、统计窗口与附件实际单位。' * amendment_padding)
    original_ref, _ = _single_business_publish(loop, _single_business_upload(loop, 180, 'original.csv'),
                                              180, initial=True, user=original)
    new_ref, new_answer = _single_business_publish(loop,
        _single_business_upload(loop, 300, 'refund-current.csv', dated=True), 300, user=amendment,
        alias='refund_current', previous_alias='m06_promo')
    question = '丙那项，沿用当前附件，补记录数。'
    requests = []
    fresh = run(loop, ReturnAuthor(question, [('continue_analysis', {}),
        ('describe_dataset', {'name':'refund_current','record_count':True})],
        ('continue_analysis', 'describe_dataset'), [], select=original, statistic='rows'),
        requests, streaming=True)
    (tmp_path/'c14-group-sdk.json').write_text(json.dumps(requests, ensure_ascii=False), encoding='utf-8')
    c14, = [r for r in requests if r['purpose']=='execution_authorization']
    assert requests[0] is c14 and requests[1]['purpose']=='main'
    assert any(m['role']=='user' and m['content']==original for m in requests[1]['messages'])
    doc = json.loads(c14['messages'][-1]['content'])
    owner, change = doc['prior_business']
    assert owner['business_id']==change['business_id'] and owner['request_id']!=change['request_id']
    assert owner['answer_ref']['sha256']==original_ref['sha256']
    assert change['answer_ref']['sha256']==new_ref['sha256']
    assert set(owner['source_identities'])=={'m06_promo'} and 'effective_source_identities' not in owner
    assert change['effective_source_identities']=={'refund_current':doc['source_identities']['refund_current']}
    assert any(r.get('request_root') and r['source_turn']==change['request_id']
               for r in new_answer['source_snapshot']['requirements'])
    assert doc['current_request']['text']==question
    assert len(encode(doc['prior_business']).encode()) + len(encode(doc.get('prior_requests', [])).encode()) <= AUXILIARY_HISTORY_BYTES
    assert not {owner['request_id'],change['request_id']} & {r['request_id'] for r in doc.get('prior_requests', [])}
    for row, text, shortened in ((owner,original,padding>2),(change,amendment,amendment_padding>0)):
        if not shortened:
            assert row['text']==text
            continue
        excerpt = row['text_excerpt']
        assert excerpt['sha256']==digest(text) and excerpt['original_chars']==len(text)
        assert text.startswith(excerpt['head']) and text[excerpt['tail_start']:]==excerpt['tail']
        assert len(excerpt['head'])<excerpt['tail_start']<len(text)
    assert (owner.get('text') or owner['text_excerpt']['head']).startswith('渠道丙退款方案，')
    assert any(c['value']==2 and c['target'].get('dataset')=='refund_current' and c['target'].get('statistic')=='rows'
               for c in fresh['source_snapshot']['claims'])
    assert all(r['status']=='answered' for r in fresh['requirement_outcomes']), fresh['issues']


@pytest.mark.parametrize('position', ['head', 'middle', 'tail', 'competing', 'insufficient-budget',
                                       'quoted', 'prefixed', 'wrong-vote', 'mixed',
                                       'rewrite-first', 'reserve-upload', 'mixed-with-reserve', 'early-submit',
                                       'rewrite-then-independent'])
def test_c14_keeps_the_literal_basis_for_a_business_reference(engine, tmp_path, monkeypatch, position):
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.turns import AUXILIARY_HISTORY_BYTES
    from tests.test_upload_object_binding import _single_business_publish, _single_business_upload

    loop, cfg = engine
    other = '渠道丁退款复核，请把本轮附件加载为 refund_other，并报告 amount 合计。'
    if position in {'competing', 'insufficient-budget'}:
        other += ('请保留统计范围和实际业务单位。' * 240
                  + '不要把这项业务简称为“小雪豹”。' + '报告应保留来源与复核条件。' * 240)
    if position in {'wrong-vote','mixed','rewrite-first','reserve-upload','mixed-with-reserve',
                    'early-submit','rewrite-then-independent'}:
        other += '不得把本业务简称为“小雪豹”' + '，报告须写明退款来源和统计范围' * 310 + '。'
    other_ref, _ = _single_business_publish(loop, _single_business_upload(loop, 900, 'other.csv'),
        900, initial=True, user=other, alias='refund_other')
    title = '渠道丙退款方案，请把本轮附件加载为 m06_promo，并报告 amount 合计。'
    alias = '后续把这项业务简称为“小雪豹”。'
    before = '请保留退款原因、受理渠道、统计窗口和单位。' * 160
    after = '说明业务口径、账期、记录粒度与数据来源。' * 150
    parts = {'head': (alias,before,after), 'tail': (before,after,alias)}
    original = title + ''.join(parts.get(position, (before,alias,after)))
    original_ref, _ = _single_business_publish(loop, _single_business_upload(loop, 180, 'original.csv'),
        180, initial=True, user=original)
    amendment = '请把 m06_promo 改用本轮附件 refund-current.csv，载入 refund_current，报告新版 amount 合计。'
    changed_ref, _ = _single_business_publish(loop, _single_business_upload(loop, 300, 'refund-current.csv', dated=True),
        300, user=amendment, alias='refund_current', previous_alias='m06_promo')
    reference = {'quoted':'“小雪豹”', 'prefixed':'继续小雪豹'}.get(position,'小雪豹')
    question = f'{reference}那项，沿用当前附件，补记录数。'
    requests = []
    if position == 'insufficient-budget':
        from data_agent.agent.publication import turns

        monkeypatch.setattr(turns, 'AUXILIARY_HISTORY_BYTES', 600)
        run(loop, ReturnAuthor(question, [], (), [{'purpose':'knowledge','text':'需要确定要补记录数的是哪项业务。'}]),
            requests, streaming=True)
        (tmp_path/'literal-reference-sdk.json').write_text(json.dumps(requests, ensure_ascii=False), encoding='utf-8')
        c14, = [r for r in requests if r['purpose']=='execution_authorization']
        doc = json.loads(c14['messages'][-1]['content'])
        assert doc['prior_reference_incomplete'] is True
        assert doc['prior_business']==[] and doc.get('prior_requests', [])==[]
        assert sum(r['tool_name']=='describe_dataset' for r in loop.context.analysis_state.tool_receipts)==3
        return
    if position in {'rewrite-first','early-submit','rewrite-then-independent'}:
        from data_agent.llm.client import ToolCall

        _single_business_upload(loop, 400, 'spare.csv', dated=True)
        question = '请把小雪豹那项的旧答改成简明表述。另请计算本轮独立附件 spare.csv 的记录数。'

        class PrematureAuthor(ReturnAuthor):
            proposed_rewrite = False

            def chat(self, messages, system='', tools=None, **kwargs):
                if '</accepted_answer_contract>\n' in system:
                    view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                    slot, = [slot for slot, aid in view['answer_slots'].items() if aid==other_ref['answer_id']]
                    if position=='rewrite-first' or (position=='rewrite-then-independent' and not self.proposed_rewrite):
                        self.proposed_rewrite = True
                        return Response(tool_calls=[ToolCall('wrong_rewrite','rewrite_answer',
                            {'source_answer':slot, 'scope':'turn', 'audience':'plain', 'content':[]})])
                return super().chat(messages, system, tools, **kwargs)

        executes = position=='rewrite-then-independent'
        actions = [('start_analysis',{'datasets':['spare']}),
                   ('describe_dataset',{'name':'spare','record_count':True})] if executes else []
        author = PrematureAuthor(question, actions, (), [{'purpose':'limitation','text':'历史原答尚未确定。'}],
                                 statistic='rows' if executes else None)
        state = loop.context.analysis_state
        before = len(state.accepted_answers), len(state.tool_receipts)
        loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
        events = list(loop.stream_turn(question))
        (tmp_path/'obligation-binding-sdk.json').write_text(json.dumps(requests,ensure_ascii=False),encoding='utf-8')
        assert not [r for r in requests if r['purpose']=='execution_authorization']
        fresh_receipts = state.tool_receipts[before[1]:]
        assert [r['tool_name'] for r in fresh_receipts]==(['start_analysis','describe_dataset'] if executes else [])
        root, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text']==question]
        assert not root.get('source_answer_id')
        if position == 'rewrite-first':
            error, = [e for e in events if e['type']=='error']
            assert error['code']=='execution_rewrite_scope'
            assert len(state.accepted_answers)==before[0]
        else:
            assert len(state.accepted_answers)==before[0]+1
            from data_agent.agent.publication.runtime import read_answer

            answer = read_answer(loop.session_id, state.accepted_answers[-1])
            outcome, = [item for item in answer['requirement_outcomes'] if item['requirement_id']==root['id']]
            assert outcome['status']!='answered'
            if executes:
                assert '历史业务义务尚无本轮已核绑定' in outcome['reason']
                assert {(c['target'].get('dataset'), c['value']) for c in answer['source_snapshot']['claims']
                        if c['target'].get('statistic')=='rows'}=={('spare',2)}
            else:
                assert 'spare' in outcome['reason']
        return
    if position in {'wrong-vote','mixed','reserve-upload','mixed-with-reserve'}:
        mixed = position in {'mixed','mixed-with-reserve'}
        reserve = position in {'reserve-upload','mixed-with-reserve'}
        independent = 'independent' if mixed else None
        if mixed:
            _single_business_upload(loop, 400, 'independent.csv', dated=True)
            question += '另外请计算本轮独立附件 independent.csv 的记录数。'
        if reserve:
            first_uploads = loop._current_uploads['uploads'] if mixed else []
            _single_business_upload(loop, 700, 'spare.csv', dated=True)
            loop._current_uploads['uploads'] = first_uploads + loop._current_uploads['uploads']
            if not mixed:
                question = '请计算小雪豹那项换源后旧附件的记录数。'
            question += '另附 spare.csv，仅作备用。\n分析文件: spare.csv'
        author = UnresolvedReferenceAuthor(question, other, independent=independent)
        if reserve:
            author.attempt_historical = mixed
            author.untrusted_measurements = [('start_analysis', {'datasets':['spare']}),
                                             ('describe_dataset', {'name':'spare', 'record_count':True})]
            author.authorization_permissions += ('start_analysis',)
        if position == 'mixed-with-reserve':
            author.untrusted_measurements.append(('describe_dataset', {'name':'independent', 'sum_columns':['amount']}))
        answer = run(loop, author, requests, streaming=True)
        (tmp_path/'literal-reference-sdk.json').write_text(json.dumps(requests, ensure_ascii=False), encoding='utf-8')
        c14, = [r for r in requests if r['purpose']=='execution_authorization']
        assert requests.index(c14) == (2 if mixed else 0)
        doc = json.loads(c14['messages'][-1]['content'])
        assert doc['prior_reference_incomplete'] is True
        assert doc['schema'].endswith('.v3' if mixed else '.v2')
        state = loop.context.analysis_state
        root, = [r for r in state.answer_requirements if r.get('request_root')
                 and r.get('source_message_ref')==doc['binding']['request_id']]
        record = root['execution_authorization']
        assert record['allowed_contracts']=={}
        raw = json.loads((cfg.sessions_resolved/loop.session_id/record['response_ref']['path']).read_bytes())
        response, = raw['tool_calls']
        expected_votes = {'continue_analysis'} if mixed else {'continue_analysis','describe_dataset'}
        if reserve and not mixed:
            expected_votes.add('start_analysis')
        assert {doc['tool_catalog'][slot]['name'] for slot in response['arguments']['allowed_slots']} == expected_votes
        assert set(root.get('local_analysis_sources', {})) == ({'independent'} if mixed else set())
        measurements = [r for r in state.tool_receipts if r.get('request_requirement_id')==root['id']
                        and r['tool_name']!='tool_search']
        assert [r['tool_name'] for r in measurements] == (['start_analysis','describe_dataset'] if mixed else [])
        assert not root.get('business_request') or root['business_request']['action']=='start_analysis'
        accepted = {part['ref'] for part in answer['render_trace']
                    if part['kind']=='claim' and part['disposition']=='accepted'}
        claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in accepted]
        assert {(c['target']['dataset'],c['target']['statistic'],c['value']) for c in claims} == (
            {('independent','rows',2)} if mixed else set())
        outcome, = [item for item in answer['requirement_outcomes'] if item['requirement_id']==root['id']]
        assert outcome['status'] in {'needs_confirmation','partial'}
        assert '历史业务指代依据不全' in outcome['reason']
        from data_agent.agent.execution_authorization import require_resolved_reference
        from data_agent.agent.publication.contracts import ContractError

        with pytest.raises(ContractError) as unresolved:
            require_resolved_reference(loop)
        assert unresolved.value.code=='execution_reference_unresolved'
        return
    answer = run(loop, ReturnAuthor(question, [('continue_analysis', {}),
        ('describe_dataset', {'name':'refund_current','record_count':True})],
        ('continue_analysis','describe_dataset'), [], select=original, statistic='rows'), requests, streaming=True)
    (tmp_path/'literal-reference-sdk.json').write_text(json.dumps(requests, ensure_ascii=False), encoding='utf-8')
    c14, = [r for r in requests if r['purpose']=='execution_authorization']
    assert requests[0] is c14 and requests[1]['purpose']=='main'
    assert any(m['role']=='user' and m['content']==original for m in requests[1]['messages'])
    doc = json.loads(c14['messages'][-1]['content'])
    rows = {r['answer_ref']['sha256']: r for r in doc['prior_business'] if 'answer_ref' in r}
    base, change = rows[original_ref['sha256']], rows[changed_ref['sha256']]
    assert base['business_id']==change['business_id'] and base['request_id']!=change['request_id']
    assert change['text']==amendment
    assert change['effective_source_identities']=={'refund_current':doc['source_identities']['refund_current']}
    assert len(encode(doc['prior_business']).encode()) + len(encode(doc.get('prior_requests', [])).encode()) <= AUXILIARY_HISTORY_BYTES

    def check_quote(row, text, quote):
        excerpt = row.get('text_excerpt', {})
        visible = [row.get('text', ''), excerpt.get('head', ''), excerpt.get('tail', '')]
        for span in excerpt.get('reference_spans', []):
            assert span['text']==text[span['start']:span['end']]
            visible.append(span['text'])
        assert any(quote in part for part in visible)

    check_quote(base, original, alias)
    if position == 'competing':
        competing = rows[other_ref['sha256']]
        assert competing['business_id']!=base['business_id']
        check_quote(competing, other, '不要把这项业务简称为“小雪豹”。')
    assert all(r['status']=='answered' for r in answer['requirement_outcomes']), answer['issues']
    assert any(c['value']==2 and c['target'].get('dataset')=='refund_current' and c['target'].get('statistic')=='rows'
               for c in answer['source_snapshot']['claims'])



@pytest.mark.parametrize('case', ['rewrite-other','rewrite-exact','rewrite-unbound','rewrite-singleton',
                                  'history-skipped','wrong-metric','exact-sum'])
def test_original_obligations_survive_authorization_and_terminal_selection(engine, tmp_path, case):
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.runtime import read_answer
    from tests.support.execution_authorization import authorization_response, is_authorization_request
    from tests.test_upload_object_binding import _single_business_publish, _single_business_upload

    loop, cfg = engine
    state = loop.context.analysis_state
    refs = {}
    if case.startswith('rewrite') or case=='history-skipped':
        other = '渠道丁退款复核，请把本轮附件加载为 refund_other，并报告 amount 合计。'
        original = '渠道丙退款方案，请把本轮附件加载为 m06_promo，并报告 amount 合计。后续把这项业务简称为“小雪豹”。'
        change = '请把 m06_promo 改用本轮附件 refund-current.csv，载入 refund_current，报告新版 amount 合计。'
        refs['other'], _ = _single_business_publish(loop, _single_business_upload(loop,70,'other.csv'),
            70, initial=True, user=other, alias='refund_other')
        if case!='rewrite-singleton':
            _single_business_publish(loop, _single_business_upload(loop,180,'original.csv'),
                180, initial=True, user=original)
            refs['current'], _ = _single_business_publish(loop,
                _single_business_upload(loop,300,'refund-current.csv',dated=True),
                300, user=change, alias='refund_current', previous_alias='m06_promo')
    if case.startswith('rewrite'):
        question = {'rewrite-unbound':'请把前面那份正式答复改成简明表述。',
                    'rewrite-singleton':'请把尚未提供的月度预算正式答复改成简明表述。'}.get(
                        case,'请把“小雪豹”的正式答复改成简明表述。')
        target = refs['current' if case=='rewrite-exact' else 'other']['answer_id']

        class RewriteAuthor(ReturnAuthor):
            def chat(self, messages, system='', tools=None, **kwargs):
                if is_authorization_request(tools):
                    doc = json.loads(messages[-1]['content'])
                    return authorization_response(doc, permitted=(), history_answer_id=target
                                                  if case not in {'rewrite-unbound','rewrite-singleton'} else None)
                if '</accepted_answer_contract>\n' in system:
                    view = json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    slot, = [k for k, aid in view['answer_slots'].items() if aid==target]
                    return Response(tool_calls=[ToolCall('rewrite_target','rewrite_answer',dict(
                        source_answer=slot,scope='turn',audience='plain',content=[]))])
                return super().chat(messages, system, tools, **kwargs)

        author = RewriteAuthor(question, [], (), [], select=None)
    else:
        _single_business_upload(loop,400,'independent.csv',dated=True)
        history = case=='history-skipped'
        question = ('继续小雪豹那项，沿用换源后的附件，补记录数。另请计算本轮独立附件 independent.csv 的记录数。'
                    if history else '请计算本轮独立附件 independent.csv 的 amount 合计。')
        args = {'sum_columns':['amount'], 'record_count':False} if case=='exact-sum' else {'record_count':True}
        actions = [('start_analysis',{'datasets':['independent']}),
                   ('describe_dataset',{'name':'independent',**args})]
        author = ReturnAuthor(question, actions, (), [], select=None, statistic='sum' if case=='exact-sum' else 'rows')

    before = len(state.accepted_answers), len(state.tool_receipts)
    captured = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author,captured)
    events = list(loop.stream_turn(question))
    (tmp_path/'obligation-originals.json').write_text(json.dumps(
        {'sdk':captured,'events':events},ensure_ascii=False),encoding='utf-8')
    root, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text']==question]
    fresh = state.tool_receipts[before[1]:]
    authorization = [r for r in captured if r['purpose']=='execution_authorization']
    if case.startswith('rewrite'):
        c14, = authorization
        document = json.loads(c14['messages'][-1]['content'])
        assert document['current_request']['text']==question
        assert any(row.get('answer_ref',{}).get('answer_id')==target for row in document['prior_business'])
        assert fresh==[]
        if case!='rewrite-exact':
            assert len(state.accepted_answers)==before[0] and 'source_answer_id' not in root
            assert any(e.get('code')=='execution_reference_unresolved' for e in events)
            return
        assert root['source_answer_id']==target
    else:
        assert authorization==[]
        expected = ['start_analysis'] if case=='wrong-metric' else ['start_analysis','describe_dataset']
        assert [r['tool_name'] for r in fresh]==expected
    assert len(state.accepted_answers)==before[0]+1
    answer = read_answer(loop.session_id,state.accepted_answers[-1])
    outcome, = [r for r in answer['requirement_outcomes'] if r['requirement_id']==root['id']]
    accepted = {r['ref'] for r in answer['render_trace'] if r['kind']=='claim' and r['disposition']=='accepted'}
    values = {(r['target'].get('dataset'),r['target'].get('statistic'),r['value'])
              for r in answer['source_snapshot']['claims'] if r['id'] in accepted}
    if case=='wrong-metric':
        assert not values and outcome['status']!='answered' and 'amount 合计' in outcome['reason']
        assert '测量结果（independent / amount / 合计）：未计算' in answer['body']
    elif case=='history-skipped':
        assert values=={('independent','rows',2)}
        assert outcome['status']=='partial' and '历史业务义务' in outcome['reason']
        assert '历史业务义务尚无本轮已核交付' in answer['body']
    elif case=='exact-sum':
        assert values=={('independent','sum',400)} and outcome['status']=='answered'
    else:
        assert ('refund_current','sum',300) in values and all(value[0]!='refund_other' for value in values)


def _c14_shared_budget(engine, tmp_path, question, *, distinct_sources=False,
                       attachment_reference=False, heterogeneous=False, switch_attachment=False):
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.turns import AUXILIARY_HISTORY_BYTES
    from tests.test_native_business_contracts import seed

    loop, _ = engine
    seed(loop)
    requests = []
    state = loop.context.analysis_state
    originals = {}
    if distinct_sources:
        from data_agent.tools.data_io import load_data
        for index in range(1, 6):
            dataset = f'orders_{index}'
            path = tmp_path / f'{dataset}.csv'
            path.write_text(f'amount\n{index * 10}\n', encoding='utf-8')
            assert json.loads(load_data(str(path), dataset))['status'] == 'loaded'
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
    offset = len(requests)
    # The named source is necessary context, even when the independent C14 vote denies calculation.
    run(loop, ReturnAuthor(question, [('continue_analysis', {})], ('continue_analysis',), [],
                           select=original), requests, streaming=True)
    dispatched = requests[offset:]
    authorization, = [r for r in dispatched if r['purpose']=='execution_authorization']
    document = json.loads(authorization['messages'][-1]['content'])
    (tmp_path / 'c14-budget-sdk.json').write_text(json.dumps(dispatched, ensure_ascii=False), encoding='utf-8')
    assert dispatched[0] is authorization and dispatched[1]['purpose']=='main'
    assert any(m.get('content')==original for m in dispatched[1]['messages'] if m['role']=='user')
    candidate = next((r for r in document['prior_business'] if r['business_id']==owner['id']), None)
    assert candidate is not None, [r['text'][:15] for r in document['prior_business']]
    assert candidate['request_id']==owner['source_message_ref'] and candidate['text']==original
    assert candidate['answer_ref']['answer_id']==reference['answer_id'] and candidate['answer_ref']['sha256']==reference['sha256']
    assert sum(len(encode(row).encode()) for row in document['prior_business']) + sum(
        len(row['text'].encode()) for row in document.get('prior_requests', [])) <= AUXILIARY_HISTORY_BYTES
    receipts = [r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(receipts)==(6 if switch_attachment else 5)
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
        assert len(matched) == 1, [row['text'][:65] for row in document['prior_business']]
        change, = matched
        assert change['business_id'] == owner['id']
        assert change['answer_ref']['answer_id'] == replacement_ref['answer_id']
        assert change['answer_ref']['sha256'] == replacement_ref['sha256']
        assert change['effective_source_identities'] == {'refund_current': document['source_identities']['refund_current']}
        assert change['request_id'] != candidate['request_id']
        assert any(r['source_turn'] == change['request_id'] and r.get('request_root')
                   for r in replacement_answer['source_snapshot']['requirements'])


def test_many_valid_archives_keep_oldest_request_for_cold_consumers(engine, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from data_agent.agent.compact import CompactState, compact_history
    from data_agent.agent.publication.requirements import _source
    from data_agent.session.history import branch_session, load_canonical_history
    from data_agent.session.public_messages import public_messages
    from data_agent.tools.report import _conversation_source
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
    _, source = _conversation_source(loop.session_id, include_charts=False)
    assert len(source['archives']) == 34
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
