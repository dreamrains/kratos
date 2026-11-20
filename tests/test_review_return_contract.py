from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Sealed bad review returns, the one-request repair instruction, and the
duplicate-key stream guard.

The six 8fb5051 review responses were all accepted by transport yet each
broke the return contract: renamed slots (0003), request-side material at
the top level (0017/0022/0031/0035), and a missing slot (0026). The
documents below copy those deviation shapes verbatim with abbreviated
reasons; the receiver judges shape, never prose length. The repair
instruction and the runaway repeated-key stream pin the other two 11-15
deviations through the real boundaries.
"""
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_trusted_publication_runtime import draft, request
from tests.support.audit_return import bind

SEALED = 'tmp/n2-n15g-real-full-02/provider-requests'
# 0003: renamed slots text_part_0/request_part_1.
RENAME_SLOTS = {'command': 'submit_review', 'decisions': {
    'text_part_0': {'disposition': 'accept', 'reason': '通用知识解释正确，未含无据数值。'},
    'request_part_1': {'disposition': 'accept', 'reason': '原问已由正文完整回答。'}}}
# 0017/0022/0031/0035: request-side material returned at the top level.
TOP_LEVEL_INPUT = {'command': 'submit_review',
                   'decisions': {'part_0': {'disposition': 'accept', 'reason': '本段与已核事实一致。'}},
                   'uncovered_request_spans': []}


def _six_sealed_documents():
    documents = {}
    try:
        for number, name in [('0003', 'renamed-slots'), ('0017', 'top-level-17'),
                             ('0022', 'top-level-22'), ('0026', 'missing-slot'),
                             ('0031', 'top-level-31'), ('0035', 'top-level-35')]:
            raw = json.load(open(f'{SEALED}/{number}-response.json', encoding='utf-8'))
            documents[name] = json.loads(raw['choices'][0]['message']['content'])
        return documents
    except OSError:
        return None


def _scoped_request_with_parts(loop, parts_text):
    request(loop, '请解释 p 值的定义并给出正确解读。',
            {'kind': 'text', 'text': parts_text})
    snapshot = component_snapshot(loop)
    return snapshot


def _publish_with_auditor(loop, auditor, part_count=1):
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.service import PublicationService
    request(loop, '请解释 p 值的定义并给出正确解读。', kind='knowledge')
    snapshot = component_snapshot(loop)
    payload = json.loads(draft(snapshot))
    parts = payload['sections'][0]['parts']
    for i in range(part_count):
        parts.append({'kind': 'text', 'purpose': 'interpretation',
                      'text': '第%d段：p 值是原假设成立时观察到当前或更极端数据的概率。' % i, 'claim_refs': []})
    return compose_component(PublicationService(snapshot, auditor=auditor), sections=_component_json.loads(encode(payload)).get('sections', [])).as_dict()


def test_sealed_bad_review_returns_are_rejected_at_their_own_boundary(engine):
    documents = _six_sealed_documents()
    if documents is None:  # The sealed originals stay in the diagnostic tree.
        documents = {'renamed-slots': RENAME_SLOTS, 'top-level-17': TOP_LEVEL_INPUT,
                     'top-level-22': TOP_LEVEL_INPUT, 'top-level-31': TOP_LEVEL_INPUT,
                     'top-level-35': TOP_LEVEL_INPUT}
    loop, _ = engine
    expectations = {'renamed-slots': 'incomplete', 'missing-slot': 'incomplete',
                    'top-level-17': 'unavailable', 'top-level-22': 'unavailable',
                    'top-level-31': 'unavailable', 'top-level-35': 'unavailable'}
    for name, document in documents.items():
        def auditor(scoped, document=document):
            return bind(scoped, document)
        # Six real text-part slots make the sealed missing-slot shape real.
        answer = _publish_with_auditor(loop, auditor, part_count=6)
        assert answer['audit_status'] == expectations[name], (name, answer['audit_status'])
        assert answer['requirement_outcomes'][0]['status'] != 'answered', name


def test_legal_review_contract_reaches_a_formal_answer(engine):
    from tests.test_trusted_publication_pipeline import accept_all
    from tests.support.rendered_text import visible_text
    from tests.test_trusted_publication_runtime import execute
    from data_agent.agent.publication.service import PublicationService
    loop, _ = engine
    request(loop, '分析 orders 的记录数。', {'kind': 'measurement',
                                            'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop, 'describe_dataset', {'name': 'orders', 'record_count': True})
    snapshot = component_snapshot(loop)
    payload = json.loads(draft(snapshot))
    payload['sections'][0]['parts'].append({'kind': 'text', 'purpose': 'interpretation',
        'text': '记录数为当前读取表的行数，未作业务去重。', 'claim_refs': []})
    from data_agent.agent.publication.contracts import encode as _encode
    answer = compose_component(PublicationService(snapshot, auditor=accept_all), sections=_component_json.loads(_encode(payload)).get('sections', [])).as_dict()
    assert answer['audit_status'] == 'reviewed', answer
    assert answer['requirement_outcomes'][0]['status'] == 'answered', answer
    assert '12' in visible_text(answer['body'])


@pytest.mark.parametrize('case, status', [('legal', 'reviewed'), ('renamed-slots', 'incomplete'),
    ('top-level-17', 'unavailable'), ('top-level-22', 'unavailable'), ('missing-slot', 'incomplete'),
    ('top-level-31', 'unavailable'), ('top-level-35', 'unavailable')])
def test_review_contract_is_sent_and_enforced_at_the_sdk(engine, tmp_path, case, status):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.m05_transport import M05Transport, _original_prompts
    from tests.support.publication_runtime import is_publication_review, published_refs
    from tests.test_shared_contract_normal_chains import _answer, _events
    from tests.test_unified_source_admission import _upload, M05_PROMPT
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    replay = M05Transport(original_calculation=_original_prompts()[0])
    seen = []

    def transport(**kwargs):
        response = replay(**kwargs)
        if is_publication_review(kwargs['messages'][0]['content']):
            view = json.loads(kwargs['messages'][-1]['content'])
            contract = view['response_contract']
            assert contract['keys'] == ['command', 'decisions']
            assert set(contract['decision_slots']) == view['parts'].keys()
            assert all(part['return_contract'] for part in view['parts'].values())
            assert 'uncovered_request_spans' not in contract['keys']
            assert kwargs['response_format'] == {'type': 'json_object'}
            if case != 'legal':
                sealed = _six_sealed_documents()
                if sealed:
                    document = sealed[case]
                elif case == 'missing-slot':
                    document = json.loads(response.choices[0].message.content)
                    document['decisions'].pop(contract['decision_slots'][-1])
                else:
                    document = RENAME_SLOTS if case == 'renamed-slots' else TOP_LEVEL_INPUT
                response.choices[0].message.content = json.dumps(document, ensure_ascii=False)
            seen.append(view)
        return response

    client = LLMClient(model_id='private/m05-audit-contract', max_tokens=4096, transport=transport,
                       request_policy=ONE_SHOT)
    app = create_app()
    manager = app.config['agent_manager'] = AgentManager(client_factory=lambda **_: client,
                                                        auxiliary_client_factory=client.for_purpose)
    sid = 'audit_m05_' + case
    with app.test_client() as http:
        ticket = _upload(http, 'M01-sales')
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': M05_PROMPT, 'uploads': [ticket]}))
        _, _, answer = _answer(http, manager, sid, events, audit_status=status)
    assert len(seen) == 1
    assert {claim['value'] for claim in answer['source_snapshot']['claims']
            if claim['id'] in published_refs(answer, 'claim')} == {12, 120}
    outcome, = answer['requirement_outcomes']
    assert outcome['status'] == ('answered' if case == 'legal' else 'partial')
    (tmp_path / 'audit-request.json').write_text(json.dumps(seen[0], ensure_ascii=False), encoding='utf-8')


def test_repair_instruction_exits_later_requests_but_keeps_this_round(engine, monkeypatch):
    from data_agent.agent.loop import AgentLoop
    loop, _ = engine
    feedback = {'role': 'system', 'context_kind': 'terminal_feedback',
                'content': json.dumps({'error_type': 'terminal_parts_repair',
                                       'repair': {'instruction': '只替换具名坏部件。'}}, ensure_ascii=False)}
    loop._turn_finalization_recovery_used = True
    loop._publication_turn_id = 'turn_current'
    same_round = dict(feedback, content=feedback['content'] + ' same-round',
                      feedback_request_id='msg_later_request', feedback_turn_id='turn_current')
    loop.messages.append(feedback)
    loop.messages.append({'role': 'user', 'request_id': 'msg_later_request',
                          'content': '下一个独立请求。'})
    loop.messages.append(same_round)
    captured = {}
    original = AgentLoop._provider_messages

    def spy(self):
        captured['messages'] = original(self)
        return captured['messages']

    monkeypatch.setattr(AgentLoop, '_provider_messages', spy)
    import data_agent.agent.loop as loop_module
    from data_agent.agent.compact import validate_tool_message_sequence
    messages = loop._provider_messages()
    serialized = json.dumps(messages, ensure_ascii=False, default=str)
    # The old request's instruction is gone; this round's own repair stays.
    assert 'same-round' in serialized
    assert serialized.count('只替换具名坏部件。') == 1
    # The journal original remains readable in the loop history.
    assert any(m.get('context_kind') == 'terminal_feedback' and 'same-round' not in m.get('content', '')
               for m in loop.messages)
    loop.messages.append({'role': 'assistant', 'content': '已经修复。'})
    assert '只替换具名坏部件。' not in json.dumps(loop._provider_messages(), ensure_ascii=False)


def _chunk(text=None, arguments=None, index=0, finish=None, call_id=None, name=None):
    from types import SimpleNamespace as NS
    delta = {'content': text, 'reasoning_content': None, 'tool_calls': None}
    if arguments is not None or call_id or name:
        function = NS(name=name or '', arguments=arguments or '')
        delta['tool_calls'] = [NS(index=index, id=call_id or '', function=function)]
    return NS(choices=[NS(delta=NS(**delta), finish_reason=finish)], usage=None)


def test_duplicate_key_stream_guard_boundaries():
    from data_agent.llm.client import DuplicateToolArgumentKey, _DuplicateKeyStreamGuard

    # Same-object duplicate, key name split across stream-chunk boundaries;
    # feed receives the whole accumulated buffer each time, as the stream does.
    guard = _DuplicateKeyStreamGuard()
    with pytest.raises(ValueError):
        buffer = ''
        for piece in ['{"answer": "a", "prod', 'uct', 's": [1], "pro', 'ducts": [2]}']:
            buffer += piece
            guard.feed(buffer)

    # The same text inside a string value never matches a key.
    guard = _DuplicateKeyStreamGuard()
    guard.feed('{"note": "products and more products", "products": [1]}')

    # Different objects may legally reuse one key name.
    guard = _DuplicateKeyStreamGuard()
    guard.feed('{"a": {"products": [1]}, "b": {"products": [2]}}')

    guard = _DuplicateKeyStreamGuard()
    guard.feed(r'{"ab": 1, "a\nb": 2}')
    guard = _DuplicateKeyStreamGuard()
    prefix = r'{"a": 1, "\u00'
    guard.feed(prefix)
    with pytest.raises(ValueError, match='^a$'):
        guard.feed(prefix + '61": 2}')


@pytest.mark.parametrize('transport_closes', [True, False])
def test_stream_aborts_early_on_repeated_products_key(tmp_path, monkeypatch, transport_closes):
    from data_agent.llm.client import LLMClient, DuplicateToolArgumentKey, StreamComplete
    from data_agent.agent import context
    from scripts.testing.run_p08_real_matrix import ProviderLedger
    from scripts.testing.run_p08_http_matrix import _closed_stream_proofs
    from types import SimpleNamespace

    monkeypatch.setattr(context, 'get_current_context', lambda: SimpleNamespace(session_id='local-replay'))
    pieces = ['{"answer": "a", "products": [1, 2]', ', "products": [3]']
    # Mirror the sealed runaway shape: after the duplicate completes, a full
    # 8,909-repeat stream would still be pending; the guard must stop first.
    pending = [', "products": [%d]' % i for i in range(3, 8909)]

    received = []

    class FakeStream:
        def __iter__(self):
            for index, piece in enumerate([*pieces, *pending]):
                received.append(piece)
                chunk = _chunk(arguments=piece, call_id='call_1' if index == 0 else None,
                               name='submit_answer' if index == 0 else None)
                chunk.model_dump = lambda part=piece: {'choices': [{'delta': {'arguments': part}}]}
                yield chunk

        def close(self):
            return transport_closes

    ledger = ProviderLedger(tmp_path / 'provider-calls.jsonl', 1, allow_closed_stream_failures=True)
    completion = ledger.wrap(lambda **_: FakeStream())
    client = LLMClient.__new__(LLMClient)
    client.timeout = 3
    client._stream_lock = __import__('threading').Lock()
    client._cancelled = __import__('threading').Event()
    client._active_stream = None
    client._received_delta = False
    client._silent_truncation = lambda response: False
    client._request = lambda kwargs: completion(stream=True)
    client._admit_request = lambda kwargs: None
    client._observe_response = lambda response: response
    client.request_policy = __import__('types').SimpleNamespace(max_attempts=1)
    seen = []
    with pytest.raises(DuplicateToolArgumentKey) as raised:
        for event in client._stream_attempt({}):
            seen.append(event)
    assert raised.value.key == 'products' and raised.value.tool_name == 'submit_answer'
    # No complete terminal was ever surfaced from the aborted stream.
    assert not any(isinstance(event, StreamComplete) for event in seen)
    assert received == pieces
    events = [json.loads(line) for line in ledger.path.read_text('utf-8').splitlines()]
    assert [row['event'] for row in events] == ['started', 'dispatched', 'stream_failed']
    closed = events[-1]
    assert closed['error_origin'] == 'local_contract' and closed['reader_unwound']
    assert closed['response_complete'] is False and closed['received_chunks'] == 2
    assert closed['transport_closed'] is transport_closes
    assert _closed_stream_proofs(events, tmp_path) == ({1: 'local-replay'} if transport_closes else {})
    assert ledger._provider_fault is not transport_closes


def test_first_question_tools_carry_on_demand_contracts(engine):
    """The 83,679-byte sealed baseline shrinks by attributable conditions."""
    import json as _json
    from tests.test_trusted_publication_runtime import request as _request
    loop, _ = engine
    _request(loop, '请先基于当前订单给出一份证据受限的事实摘要，明确计算并列出订单记录数与 amount 总额。')
    from data_agent.agent.request_context import ensure_request_root
    ensure_request_root(loop)
    tools = loop._tools_for_current_round()
    by_name = {t['name']: t for t in tools}
    # No prior business: the continuation contract is not offered at all.
    assert 'continue_analysis' not in by_name and 'withdraw_current_analysis' not in by_name
    # No measurement awaits scope confirmation: the necessary-scope card is a
    # compact stub, and the remaining named witnesses stay callable.
    ask = by_name['ask_user_question']
    stub = ask['parameters']['properties']['necessary_scope']
    assert stub.get('type') == 'string'
    total = sum(len(_json.dumps(t, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
                for t in tools)
    # The sealed 8fb5051 first question measured 83,679 compact bytes.
    assert total < 60_000, total
    for witness in ('tool_search', 'describe_dataset', 'preview_data', 'start_analysis',
                    'submit_answer', 'rewrite_answer'):
        assert witness in by_name, witness


def test_scope_card_and_continuation_expand_when_context_exists(engine):
    from tests.test_trusted_publication_runtime import request as _request
    loop, _ = engine
    from data_agent.agent.request_context import ensure_request_root
    _request(loop, '请单独计算现有 orders 表在 2026-01-01 当天的 amount 合计。')
    ensure_request_root(loop)
    _request(loop, '请继续按同一口径计算。')
    ensure_request_root(loop)
    state = loop.context.analysis_state
    # The current request carries a restricted measurement to confirm and an
    # already-registered business, so both on-demand contracts expand.
    root = next(r for r in state.answer_requirements if r.get('request_root')
                and r['original_text'] == '请继续按同一口径计算。')
    root['business_requirement_id'] = 'rq_existing_business'
    from data_agent.agent.request_context import LOCAL_ANALYSIS_BINDING_VERSION
    root['local_analysis_binding_version'] = LOCAL_ANALYSIS_BINDING_VERSION
    root['local_analysis_sources'] = {'orders': {'version_id': 'dv_x'}}
    root['local_analysis_binding'] = {'orders': {'filename': 'orders',
        'measurements': [{'quantity': 'sum', 'metrics': ['amount'], 'restriction': '仅 2026-01-01',
                          'original_text': '当天合计', 'source_start': 0}]}}
    state.save()
    from data_agent.agent.request_context import current_request_root
    assert current_request_root(state, loop.messages) is root
    tools = loop._tools_for_current_round()
    by_name = {t['name']: t for t in tools}
    ask = by_name['ask_user_question']
    full = ask['parameters']['properties']['necessary_scope']
    assert 'anyOf' in full and len(_dumps(full)) > 20_000
    assert 'continue_analysis' in by_name and 'withdraw_current_analysis' in by_name


def _dumps(value):
    import json
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
