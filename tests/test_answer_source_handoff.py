"""D: source delivery and execution are distinct; real guards remain owners."""
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_completed_business_continuation import completed_original, ExactContinuationRewrite
from tests.support.review_observation import observed_turn


def test_unprovided_large_batch_survives_then_closed_request_is_recoverable(tmp_path, monkeypatch):
    """27 actual outputs, not a larger KEEP_RECENT or a smaller author batch."""
    from data_agent.agent.compact import micro_compact
    from data_agent.agent.publication.answer_source import complete_reads, record_provided, provided_outputs
    from data_agent.agent.publication import facts
    from data_agent.config import get_config
    cfg = get_config()
    monkeypatch.setattr(cfg, 'sessions_dir', tmp_path / 'sessions')
    text = '原文' * 27000
    sha = hashlib.sha256(text.encode()).hexdigest()
    results, receipts, messages = {}, [], []
    for i, offset in enumerate(range(0, len(text), 2000)):
        call, rid = f'call_{i}', f'receipt_{i}'
        page = {'schema_version': 'file_page.v1', 'path': 'analyses/exact.json', 'sha256': sha,
                'offset': offset, 'end_offset': offset + 2000, 'total_chars': len(text),
                'content': text[offset:offset + 2000]}
        results[rid] = page
        receipts.append({'id': rid, 'tool_call_id': call, 'tool_name': 'read_file',
                         'request_requirement_id': 'root', 'arguments': {'expected_sha256': sha}})
        messages.append({'role': 'tool', 'tool_call_id': call, 'name': 'read_file', 'content': json.dumps(page, ensure_ascii=False)})
    # Only the delivery calculus is isolated here. Real receipt/path/source
    # qualification is exercised through the normal four-turn integration.
    monkeypatch.setattr(facts, 'load_receipt_result', lambda *, session_id, receipt_id: (None, None, results[receipt_id], None))
    state = SimpleNamespace(answer_requirements=[{'id': 'root', 'source_message_ref': 'request'}], tool_receipts=receipts)
    outgoing = []
    from threading import RLock
    loop = SimpleNamespace(session_id='delivery', context=SimpleNamespace(analysis_state=state), _tool_lock=RLock(),
                           messages=messages, _provider_messages=lambda: outgoing)
    original = deepcopy(messages)
    assert complete_reads(loop, 'request') == set()  # executed does not mean supplied
    micro_compact('delivery', messages, provided=provided_outputs(loop, 'request'))
    assert messages == original  # all 27 unseen pages survive
    outgoing[:] = deepcopy(messages)
    expected = {('analyses/exact.json', sha, 'raw', '')}
    assert complete_reads(loop, 'request') == expected
    frame = SimpleNamespace(request_id='request', turn_id='turn', history_digest='history', sources_json='{}')
    record_provided(loop, frame, {'messages': deepcopy(outgoing), 'tools': [], 'system': 'source delivery'})
    assert messages == original  # journaling cannot mutate canonical message identity
    micro_compact('delivery', messages, provided=provided_outputs(loop, 'request'))
    assert sum(m['content'].startswith('[Compacted:') for m in messages) == 19
    outgoing[:] = deepcopy(messages[-8:])
    assert complete_reads(loop, 'request') == expected  # full closed request survives cold representation
    cold = SimpleNamespace(session_id='delivery', context=loop.context, messages=messages,
                           _provider_messages=lambda: outgoing)
    assert complete_reads(cold, 'request') == expected  # original proof is read from meta/disk
    assert all('_source_provided' not in message and '_provided_content_sha256' not in message for message in messages)
    marker, = loop._source_delivery['requests']
    proof = cfg.sessions_resolved / 'delivery' / marker['path']
    proof.write_bytes(proof.read_bytes() + b' ')
    assert complete_reads(loop, 'request') == set()  # corrupt proof cannot fill 19 missing pages
    assert complete_reads(loop, 'different_request') == set()


@pytest.mark.parametrize('fault', ['gap', 'mixed_scope', 'mixed_digest', 'wrong_page', 'no_dispatch'])
def test_view_coverage_does_not_grant_partial_or_mixed_source(fault, monkeypatch):
    from data_agent.agent.publication.answer_source import complete_reads, PAGE
    from data_agent.agent.publication import facts
    pages = [{'schema_version': PAGE, 'path': 'analyses/a.json', 'sha256': 'a' * 64,
              'view_sha256': 'sha256:' + 'b' * 64, 'scope': 'turn',
              'offset': n, 'end_offset': n + 2, 'total_chars': 4, 'content': '原文'} for n in (0, 2)]
    if fault == 'gap': pages[1]['offset'] = 3
    if fault == 'mixed_scope': pages[1]['scope'] = 'session'
    if fault == 'mixed_digest': pages[1]['view_sha256'] = 'sha256:' + 'c' * 64
    results = {str(i): p for i, p in enumerate(pages)}
    receipts = [{'id': str(i), 'tool_call_id': str(i), 'tool_name': 'read_file',
                 'request_requirement_id': 'root', 'arguments': {'expected_sha256': 'a' * 64}} for i in range(2)]
    messages = [{'role': 'tool', 'tool_call_id': str(i), 'content': json.dumps(p)} for i, p in enumerate(pages)]
    if fault == 'wrong_page': messages[1]['content'] = '{}'
    state = SimpleNamespace(answer_requirements=[{'id': 'root', 'source_message_ref': 'request'}], tool_receipts=receipts)
    loop = SimpleNamespace(session_id='delivery', context=SimpleNamespace(analysis_state=state),
                           messages=messages, _provider_messages=lambda: [] if fault == 'no_dispatch' else messages)
    monkeypatch.setattr(facts, 'load_receipt_result', lambda *, session_id, receipt_id: (None, None, results[receipt_id], None))
    assert complete_reads(loop, 'request') == set()


class InvalidSourceAuthor(ExactContinuationRewrite):
    def __init__(self, answer, fault):
        super().__init__(answer)
        self.fault = fault
        self.expected_result_available = False  # independent missing-source coverage oracle
        if fault == 'denied': self.authorization_permissions = ()

    def chat(self, messages, system='', tools=None, **kwargs):
        response = super().chat(messages, system=system, tools=tools, **kwargs)
        for call in response.tool_calls:
            if call.name != 'read_file': continue
            if self.fault == 'foreign_slot': call.arguments['source_answer'] = 'answer_999'
            if self.fault == 'wrong_sha': call.arguments['expected_sha256'] = '0' * 64
            if self.fault == 'wrong_path': call.arguments['path'] = 'analyses/not_the_offered_answer.json'
            if self.fault == 'wrong_scope': call.arguments['scope'] = 'business'
            call.raw_arguments = json.dumps(call.arguments, ensure_ascii=False)
        return response


@pytest.mark.parametrize('fault', ['foreign_slot', 'wrong_sha', 'wrong_path', 'wrong_scope'])
def test_normal_entry_source_mismatch_never_reads_or_rebinds_old_answer(engine, fault):
    loop, cfg = engine
    _, owner, ref, old, raw = completed_original(loop, cfg)
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    model = InvalidSourceAuthor(old, fault)
    loop.client = loop.auxiliary_llm_client = model
    observed_turn(loop, '仅将原答按原口径重新表述，不新增计算。')
    assert loop.context.analysis_state.tool_receipts == before
    current_ref = loop.context.analysis_state.accepted_answers[-1]
    if current_ref != ref:
        # A local correct_proposal refusal can still close with an honest
        # partial answer. Saving a partial is distinct from accepting a source.
        from data_agent.agent.publication.accepted_answers import read_answer
        current = read_answer(loop.session_id, current_ref)
        assert any(o['status'] != 'answered' for o in current['requirement_outcomes'])
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw
    root = loop.context.analysis_state.answer_requirements[-1]
    assert not root.get('source_answer_id') and not root.get('necessary_deliveries')
    assert not any(r.get('presentation_role') == 'style' for r in loop.context.analysis_state.answer_requirements
                   if r.get('source_message_ref') == root['source_message_ref'])


def test_source_view_uses_saved_quantity_identity_and_never_internal_read_claims(engine):
    from data_agent.agent.publication.answer_source import build_view
    loop, cfg = engine
    _, _, _, old, _ = completed_original(loop, cfg)
    view, catalog = build_view(old, 'turn')
    assert view['body'] == old['body'] and view['content_sha256'] == old['content_sha256']
    mean, = [c for c in view['claims'] if c['target'].get('statistic') == 'mean']
    median, = [c for c in view['claims'] if c['target'].get('statistic') == '50%']
    assert mean['value'] == median['value'] == 15 and mean['id'] != median['id']
    mean_refs = {ref for ref, row in catalog.items() if row.get('claim_id') == mean['id']}
    median_refs = {ref for ref, row in catalog.items() if row.get('claim_id') == median['id']}
    assert mean_refs and median_refs and mean_refs.isdisjoint(median_refs)
    assert all(c['target'].get('tool') != 'read_file' for c in view['claims'])


class BatchedSourceAuthor(ExactContinuationRewrite):
    def __init__(self, answer, *, page_chars=500, read_scope='turn', rewrite_scope='turn'):
        super().__init__(answer)
        self.batch_page_counts = []
        self.page_chars, self.read_scope, self.rewrite_scope = page_chars, read_scope, rewrite_scope

    def chat(self, messages, system='', tools=None, **kwargs):
        marker = '</accepted_answer_contract>\n'
        if marker not in system:
            return super().chat(messages, system=system, tools=tools, **kwargs)
        from tests.support.review_observation import read_selected_answer
        from data_agent.llm.client import Response, ToolCall
        view = json.loads(system.split(marker, 1)[1])
        slot, = [slot for slot, aid in view['answer_slots'].items() if aid == self.answer['answer_id']]
        response, original = read_selected_answer(self, messages, view, slot, tools,
            page_batch=48, page_chars=self.page_chars, source_view=True, scope=self.read_scope)
        pages = []
        for message in messages:
            if message.get('role') != 'tool': continue
            try: page = json.loads(message.get('content', ''))
            except (ValueError, TypeError): continue
            if page.get('schema_version') == 'accepted_answer_source_page.v1': pages.append(page['offset'])
        self.batch_page_counts.append(len(pages))
        if response: return response
        sum_id, = [c['id'] for c in original['claims'] if c['target'].get('statistic') == 'sum'
                   and c['target'].get('metric') == 'amount']
        ref, = [key for key, row in view['answer_references'].items()
                if row.get('claim_id') == sum_id and row.get('path') == []]
        return Response(tool_calls=[ToolCall('batch_source_rewrite', 'rewrite_answer', {
            'source_answer': slot, 'scope': self.rewrite_scope, 'audience': 'plain',
            'content': [{'purpose': 'interpretation', 'text': '原合计为180；保留原来源与口径。',
                         'literal_references': [{'start': 4, 'end': 7, 'value': {'ref': ref}}]}]})])


def test_normal_source_batch_over_eight_pages_reaches_the_author_before_compaction(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    _, _, ref, old, raw = completed_original(loop, cfg)
    model = BatchedSourceAuthor(old)
    loop.client = loop.auxiliary_llm_client = model
    result = observed_turn(loop, '按原口径简述原答，保留原结果与来源，不新增计算。')
    assert max(model.batch_page_counts) > 8, model.batch_page_counts
    latest = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert latest['answer_id'] != old['answer_id'] and all(o['status'] == 'answered' for o in latest['requirement_outcomes']), result
    assert len(model.audit_requests) == 1 and '180' in latest['body']
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw
    assert not any(c['target'].get('tool') == 'read_file' for c in latest['source_snapshot']['claims'])


@pytest.mark.parametrize('read_scope', ['turn', 'session'])
def test_terminal_session_scope_requires_its_own_complete_source_read(engine, read_scope):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    _, _, ref, old, raw = completed_original(loop, cfg)
    model = BatchedSourceAuthor(old, page_chars=2000, read_scope=read_scope, rewrite_scope='session')
    loop.client = loop.auxiliary_llm_client = model
    result = observed_turn(loop, '保留原口径与结果，将会话答复改写为简述，不新增计算。')
    latest_ref = loop.context.analysis_state.accepted_answers[-1]
    if read_scope == 'session':
        latest = read_answer(loop.session_id, latest_ref)
        assert latest_ref != ref and all(o['status'] == 'answered' for o in latest['requirement_outcomes']), result
        assert len(model.audit_requests) == 1
    else:
        assert latest_ref == ref, result
        assert not loop.context.analysis_state.answer_requirements[-1].get('source_answer_id')
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw


def test_late_local_refusal_leaves_no_persisted_or_live_rewrite_relationship(engine, monkeypatch):
    from data_agent.agent.publication import turns
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = engine
    _, _, ref, old, raw = completed_original(loop, cfg)
    observed = []
    original = turns._request_part_repair
    def refuse(loop, frame, raw, channel, arguments, issues, *, prepared=None):
        if channel == 'rewrite_answer' and prepared is not None:
            disk = json.loads((cfg.sessions_resolved / loop.session_id / 'analysis_state.json').read_text('utf-8'))
            root = next(r for r in disk['answer_requirements'] if r.get('source_message_ref') == frame.request_id)
            assert not root.get('source_answer_id')
            observed.append(True)
            raise ContractError('injected_local_refusal', '具名局部准入失败，不能提交暂存关系。')
        return original(loop, frame, raw, channel, arguments, issues, prepared=prepared)
    monkeypatch.setattr(turns, '_request_part_repair', refuse)
    model = BatchedSourceAuthor(old, page_chars=2000)
    loop.client = loop.auxiliary_llm_client = model
    observed_turn(loop, '仅将原答按原口径简述，不新增计算。')
    assert observed == [True]
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')
                and r.get('source_message_ref') == loop._active_request_frame.request_id)
    assert not root.get('source_answer_id')
    assert not any(r.get('presentation_role') == 'style' and r.get('source_message_ref') == root['source_message_ref']
                   for r in loop.context.analysis_state.answer_requirements)
    assert loop.context.analysis_state.accepted_answers[-1] == ref
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw


def test_host_only_original_product_representation_keeps_the_existing_no_new_prose_path(engine):
    from tests.support.publication_runtime import NativeRewriteModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    _, _, ref, old, raw = completed_original(loop, cfg)
    receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    model = NativeRewriteModel('plain')
    loop.client = loop.auxiliary_llm_client = model
    result = observed_turn(loop, '仅重述刚才原答的既有产品，不新增正文或计算。')
    latest = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert latest['answer_id'] != old['answer_id'] and '180' in latest['body'], result
    assert all(o['status'] == 'answered' for o in latest['requirement_outcomes'])
    assert loop.context.analysis_state.tool_receipts == receipts
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw
