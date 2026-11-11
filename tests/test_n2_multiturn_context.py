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


class ReturnAuthor(_NativeProductModel):
    def __init__(self, original, actions, permitted, content):
        super().__init__('', None, None, None, [], actions,
                         terminal_content=content, authorization_permissions=permitted)
        self.bind_new_business = False
        self.original = original

    def chat(self, messages, system='', tools=None, **kwargs):
        if '</accepted_answer_contract>\n' in system:
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            assert answer_request_text(view) == self.original
            if self.actions and self.actions[0][0] == 'continue_analysis':
                tasks = view['business_tasks']['tasks']
                selected, = [task for task in tasks if task['original_text'] == A]
                self.actions[0][1]['task_id'] = selected['id']
        result = super().chat(messages, system=system, tools=tools, **kwargs)
        for call in result.tool_calls:
            if call.name == 'describe_dataset':
                result.reasoning_content = REASONING
            if call.name == 'submit_answer' and self.original in {A, C}:
                statistic = 'rows' if self.original == A else 'sum'
                call.arguments['products'] = [slot for slot, row in view['product_slots'].items()
                                              if row.get('target', {}).get('statistic') == statistic]
        return result


def run(loop, author, requests, *, streaming):
    transport = _sdk_transport(author)

    def capture(**kwargs):
        requests.append({'purpose': _request_purpose.get(), **deepcopy({
            key: value for key, value in kwargs.items() if key not in {'api_key', 'api_base'}
        })})
        return transport(**kwargs)

    client = LLMClient(model_id='private/context-test', max_tokens=65536, transport=capture,
                       request_policy=ONE_SHOT)
    loop.client = loop.auxiliary_llm_client = client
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
        ('describe_dataset', {'name': 'orders', 'sum_columns': ['amount']}),
    ], ('continue_analysis', 'describe_dataset'), []), requests, streaming=streaming)
    assert read_answer(loop.session_id, ref) == original
    assert any(c['value'] == 180 and c['target'].get('statistic') == 'sum'
               for c in returned['source_snapshot']['claims'])
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
    assert len(receipts) == 2 and receipts[0]['arguments']['record_count']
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
