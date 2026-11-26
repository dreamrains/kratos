"""Current evidence through the normal loop, not a model quality oracle."""
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
import data_agent.agent.publication.answer_source as _owner_data_agent_agent_publication_answer_source
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from copy import deepcopy
import json
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import seed
from tests.support.publication_runtime import _NativeProductModel
from tests.test_n2_request_delivery import DirectMain as LegacyDirectMain


class DirectMain(LegacyDirectMain):
    """Current public product selection; original numerical duties unchanged."""
    def __init__(self, tool, arguments, **kw):
        super().__init__(tool, arguments, **kw)
        self.selection_tool,self.selection_arguments=tool,deepcopy(arguments)

    def chat(self,messages,system='',**kw):
        response=super().chat(messages,system=system,**kw)
        for call in response.tool_calls:
            if call.name=='submit_answer':
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                call.arguments['products']=[slot for slot,row in model_product_slots(view).items()
                    if row.get('target',{}).get('tool')==self.selection_tool and (
                        row['target'].get('statistic')=='rows' and self.selection_arguments.get('record_count')
                        or row['target'].get('statistic')=='sum' and row['target'].get('metric') in self.selection_arguments.get('sum_columns',[]))]
        return response


class ContinueMain(_NativeProductModel):
    def __init__(self, *, bind=True):
        super().__init__('', None, None, None, [], [('continue_analysis', {})] if bind else [],
            terminal_content=[{'purpose':'interpretation',
                'text':'原请求已经完成，本轮没有新增计算结果。'}],
            product_filters=[], expected_root_kind='explanation',
            authorization_permissions=('continue_analysis',))
        self.views, self.sent_messages = [], []

    def chat(self, messages, system='', **kwargs):
        if '</accepted_answer_contract>\n' in system:
            self.views.append(json.loads(system.split('</accepted_answer_contract>\n', 1)[1]))
            self.sent_messages.append(deepcopy(messages))
        return super().chat(messages, system=system, **kwargs)


def test_normal_terminal_rechecks_original_without_rebuilding_catalogue(engine, monkeypatch):
    from data_agent.agent.publication import deliveries, runtime
    from data_agent.agent.publication.accepted_answers import read_answer

    loop, _ = engine
    seed(loop)
    from tests.test_n2_multiturn_context import A, C, COUNT, SUM, ReturnAuthor, run
    run(loop, ReturnAuthor(A, [('start_analysis', {'datasets': ['orders']}), COUNT],
        ('start_analysis', 'describe_dataset'), [], statistic='rows'), [], streaming=True)
    author = ReturnAuthor(C, [('continue_analysis', {}), SUM],
                          ('continue_analysis', 'describe_dataset'), [], statistic='sum')
    checked, repeated = [], []
    read_receipt, snapshot, catalogue = _owner_data_agent_agent_publication_snapshots.load_receipt_result, _owner_data_agent_agent_publication_snapshots.snapshot_for_turn, deliveries.catalogue

    def observe_receipt(*args, **kwargs):
        if getattr(loop, '_terminal_origin_state', None) is not None:
            checked.append(kwargs['receipt_id'])
        return read_receipt(*args, **kwargs)

    def observe_snapshot(*args, **kwargs):
        if getattr(loop, '_terminal_origin_state', None) is not None:
            repeated.append('snapshot')
        return snapshot(*args, **kwargs)

    def observe_catalogue(*args, **kwargs):
        if getattr(loop, '_terminal_origin_state', None) is not None:
            repeated.append('catalogue')
        return catalogue(*args, **kwargs)

    monkeypatch.setattr(_owner_data_agent_agent_publication_snapshots, 'load_receipt_result', observe_receipt)
    monkeypatch.setattr(_owner_data_agent_agent_publication_snapshots, 'snapshot_for_turn', observe_snapshot)
    monkeypatch.setattr(deliveries, 'catalogue', observe_catalogue)
    run(loop, author, [], streaming=True)
    state = loop.context.analysis_state
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    receipts = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
    sums = [r['id'] for r in receipts if r['arguments'].get('sum_columns') == ['amount']]
    assert len(sums) == 1 and sums[0] in checked
    assert not repeated
    assert '180' in answer['body']


@pytest.mark.parametrize('change', [False, True], ids=['original', 'late-frame-change'])
def test_unsealed_preview_reuses_projection_and_commit_checks_actual_frame(engine, monkeypatch, change):
    from data_agent.agent.publication import native, runtime
    from data_agent.session.workspace import Workspace
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview

    loop, _ = engine
    seed(loop)
    root_store = []
    fingerprint = Workspace._frame_fingerprint

    def observe_frame(frame):
        if list(frame.columns) == ['day', 'amount']:
            root_store.append(frame)
        return fingerprint(frame)

    checking, projections, checks = [], [], []
    native_products, verify, commit = native._native_products, _owner_data_agent_agent_publication_snapshots._verify_publication_products, runtime._commit

    def check(loop, host, read):
        checking.append('fence')
        try:
            checks.extend(rid for rid in read.native_checks if any(
                receipt['id'] == rid and receipt['tool_name'] == 'preview_data'
                for receipt in loop.context.analysis_state.tool_receipts))
            return verify(loop, host, read)
        finally:
            checking.pop()

    def observe_projection(*args, **kwargs):
        if checking:
            projections.append(args[1]['id'])
        return native_products(*args, **kwargs)

    def before_commit(loop, message, body):
        if change:
            assert root_store
            root_store[-1].iat[0, 1] = 999
        return commit(loop, message, body)

    monkeypatch.setattr(Workspace, '_frame_fingerprint', staticmethod(observe_frame))
    monkeypatch.setattr(native, '_native_products', observe_projection)
    monkeypatch.setattr(_owner_data_agent_agent_publication_snapshots, '_verify_publication_products', check)
    monkeypatch.setattr(runtime, '_commit', before_commit)
    author = ReceiptAuthor([('start_analysis', {'datasets': ['orders']}),
                            ('preview_data', {'name': 'orders', 'n': 2})],
                           lambda row: row.get('target', {}).get('tool') == 'preview_data')
    loop.client, loop.auxiliary_llm_client = author, RemainingReview()
    loop.auxiliary_llm_client.review_originals.add('预览 orders 的前两行。')
    declare_review_original(loop,original='预览 orders 的前两行。')
    loop.run_turn_structured('预览 orders 的前两行。')
    state = loop.context.analysis_state
    receipt, = [r for r in state.tool_receipts if r['tool_name'] == 'preview_data']
    assert not receipt.get('product_ref')
    assert checks.count(receipt['id']) >= 2
    assert not projections
    if change:
        assert not state.accepted_answers
    else:
        answer = accepted_answer_owner.read_answer(loop.session_id, state.accepted_answers[-1])
        assert '预览' in answer['body']
        assert any(c['target']['tool'] == 'preview_data' for c in answer['source_snapshot']['claims'])


def test_rootless_projection_cannot_publish_or_commit(engine):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import ContractError, HostSnapshot, PreparedDraft, SCHEMA, encode
    from data_agent.agent.publication.service import PublicationService
    from data_agent.session.history import load_canonical_history, save_session

    loop, _ = engine
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','content':'请核对这个原请求。','request_id':'rootless_original'})
    save_session(loop.messages,loop.session_id,extra_meta={'publication_schema':SCHEMA},merge_protect=False)
    before = load_canonical_history(loop.session_id)
    snapshot=freeze_host_snapshot(session_id=loop.session_id,turn_id='rootless_candidate',
        history_revision=before.revision,requirement_revision=loop.context.analysis_state.requirement_revision,
        mode='consultation',requirements=[],claims=[],artifacts=[],data_identities={})
    raw = encode({'schema': SCHEMA, 'sections': []})
    with pytest.raises(ContractError, match='规范原问'):
        _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop, _save=False)
    with pytest.raises(ContractError) as refused:
        runtime.publish(loop, raw)
    assert refused.value.code == 'request_terminal_draft'
    with pytest.raises(ContractError) as refused:
        runtime.publish(loop, PreparedDraft(raw, snapshot.digest, snapshot=snapshot))
    assert refused.value.code == 'request_origin'
    service=PublicationService(snapshot)
    candidate=service.publish(PreparedDraft(raw,snapshot.digest,snapshot=snapshot,
        product_admissions={},product_owners={}))
    loop._publication_service=service
    loop._accepted_answer=candidate.as_dict()
    assert 'request_origin' in runtime.commit(loop, {'role': 'assistant'}, loop._accepted_answer['body'])
    assert load_canonical_history(loop.session_id).messages == before.messages
    assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('bind', [True, False])
def test_completed_host_result_is_not_reloaded_for_short_continuation(engine, bind):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    loop, cfg = engine
    seed(loop)
    first = DirectMain('describe_dataset', {'name':'orders', 'record_count':True,'sum_columns':['amount']})
    loop.client = loop.auxiliary_llm_client = first
    declare_review_original(loop,original='报告orders记录数和amount合计。')
    loop.run_turn_structured('报告orders记录数和amount合计。')
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    old = read_answer(loop.session_id, reference)
    assert old['audit_status'] == 'reviewed' and len(first.audit_requests)==1
    assert all(r['status'] == 'answered' for r in old['requirement_outcomes'])
    old_bytes = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    producers = [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
    follow = ContinueMain(bind=bind)
    if bind:
        follow.terminal_content = []  # The new request is reviewed against the exact prior answer.
    loop.client = loop.auxiliary_llm_client = follow
    declare_review_original(loop,original='好的，继续。')
    loop.run_turn_structured('好的，继续。')
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert answer['answer_id'] != old['answer_id']
    assert all(r['status'] == 'answered' for r in answer['requirement_outcomes']), answer['issues']
    assert follow.calls == (['continue_analysis'] if bind else [])
    assert [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'] == producers
    if bind:
        review, = follow.audit_requests
        assert answer['audit_status'] == 'reviewed'
        prior, = review['historical_delivery']
        assert prior['answer_id'] == reference['answer_id'] and prior['products']
        original_reply = next(m['reply_id'] for m in loop.messages if m.get('answer_ref') == reference)
        assert '/?session_id='+loop.session_id+'&reply_id='+original_reply in answer['body']
        assert any(t.get('answer_ref') == reference and t['kind'] == 'continuation' for t in answer['render_trace'])
    else:
        # Without a business binding the host has no exact inherited proof;
        # optional prose still uses the existing once-review path.
        q, = follow.audit_requests
        assert q['claims'] == [] and {p['text'] for p in q['parts'].values() if p['kind']=='request'} == {'好的，继续。'}
        assert 'requests' not in q
    assert all(not v['claims'] and 'reusable_products' not in v and not model_product_slots(v) for v in follow.views)
    assert all('body' not in b and 'published_products' not in b
               for v in follow.views for b in v['reusable_answers'])
    assert all(any(m.get('role') == 'assistant' and m.get('content') == old['body'] for m in messages)
               and any(m.get('role') == 'tool' and m.get('name') == 'describe_dataset' for m in messages)
               for messages in follow.sent_messages)
    assert not [t for t in answer['render_trace'] if t['kind'] in {'claim','artifact'} and t['disposition'] == 'accepted']
    assert read_answer(loop.session_id, reference) == old
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == old_bytes
    saved = load_session(loop.session_id)
    message = next(m for m in saved['messages'] if m.get('answer_ref') == reference)
    assert message['content'] == old['body']
    exported = export_assistant_reply(loop.session_id, format='markdown', reply_id=message['reply_id'],
                                      title='Original host result', include_charts=False)
    assert not exported.get('error'), exported


def test_partial_continuation_keeps_original_delivery_without_dispatching_it_again(engine):
    from data_agent.agent.publication.accepted_answers import read_answer

    loop, _ = engine
    seed(loop)
    args = {'name': 'orders', 'record_count': True}
    first = DirectMain('describe_dataset', args)
    first.expected_root_outcome = 'missing'
    first.expected_result_available = False
    loop.client = loop.auxiliary_llm_client = first
    declare_review_original(loop,original='只报告orders记录数。解释比较前应固定什么口径。')
    loop.run_turn_structured('只报告orders记录数。解释比较前应固定什么口径。')
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    original = read_answer(loop.session_id, reference)
    assert original['requirement_outcomes'][0]['status'] == 'partial'
    product, = [t['ref'] for t in original['render_trace'] if t['kind'] == 'claim'
                and t['disposition'] == 'accepted']
    receipts = [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset']
    follow = ContinueMain()
    follow.actions.append(('describe_dataset', args))
    follow.authorization_permissions = ('continue_analysis', 'describe_dataset')
    follow.terminal_content = [{'purpose': 'interpretation',
                                'text': '旧答已有记录数，继续比较时应固定同一数据来源与统计口径。'}]
    follow.review_texts.add(follow.terminal_content[0]['text'])
    declare_review_original(follow, original='只报告orders记录数。解释比较前应固定什么口径。')
    loop.client = loop.auxiliary_llm_client = follow
    declare_review_original(loop,original='好的，继续。')
    result = loop.run_turn_structured('好的，继续。')
    latest = read_answer(loop.session_id, state.accepted_answers[-1])
    assert latest['answer_id'] != original['answer_id'], result
    assert [r['id'] for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'] == receipts
    assert any(v.get('prior_deliveries') for v in follow.views)
    assert follow.audit_requests
    assert all(q['historical_delivery'][0]['answer_id']==original['answer_id'] for q in follow.audit_requests)
    assert any(c['value']==12 for q in follow.audit_requests for c in q['claims'])
    prior, = [p for r in latest['source_snapshot']['requirements'] for p in r.get('prior_deliveries', ())]
    assert prior['answer_id'] == original['answer_id'] and prior['products']['claim'] == [product]
    assert not any(t.get('ref') == product and span_text(latest, t) for t in latest['render_trace'])
    assert all(r['status']=='answered' for r in latest['requirement_outcomes'])
    assert read_answer(loop.session_id, reference) == original


@pytest.mark.parametrize('partial_first', [True, False])
def test_three_turn_continuation_keeps_both_published_members(engine, partial_first):
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_canonical_history, load_session, save_session
    from data_agent.web.agent_manager import AgentManager
    from tests.support.publication_runtime import published_refs
    from tests.test_shared_contract_normal_chains import _cold_refresh_export

    loop, cfg = engine
    seed(loop)
    rows = {'name': 'orders', 'record_count': True, 'sum_columns': []}
    total = {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}
    state = loop.context.analysis_state
    first = DirectMain('describe_dataset', rows)
    if partial_first:
        first.expected_root_outcome = 'missing'
        first.expected_result_available = False
    loop.client = loop.auxiliary_llm_client = first
    declare_review_original(loop,original='请报告 orders 的记录数与 amount 合计，并说明仍未核验的口径。' if partial_first
                            else '请只报告 orders 的记录数。')
    loop.run_turn_structured('请报告 orders 的记录数与 amount 合计，并说明仍未核验的口径。' if partial_first
                            else '请只报告 orders 的记录数。')
    answer_a = read_answer(loop.session_id, state.accepted_answers[-1])
    a, = published_refs(answer_a, 'claim')
    assert answer_a['requirement_outcomes'][0]['status'] == ('partial' if partial_first else 'answered')

    second = ContinueMain()
    second.actions.append(('describe_dataset', total))
    second.authorization_permissions = ('continue_analysis', 'describe_dataset')
    second.batch_actions = True
    second.product_filters = [{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}]
    second.terminal_content = [{'purpose': 'limitation', 'text': '金额单位仍未知。'}]
    loop.client = loop.auxiliary_llm_client = second
    declare_review_original(loop,original='继续原业务，只补算尚缺的 amount 合计，保留前次记录数。' if partial_first
                            else '继续原业务，新增 amount 合计，记录数沿用前次结果。')
    loop.run_turn_structured('继续原业务，只补算尚缺的 amount 合计，保留前次记录数。' if partial_first
                            else '继续原业务，新增 amount 合计，记录数沿用前次结果。')
    answer_b = read_answer(loop.session_id, state.accepted_answers[-1])
    refs = set(published_refs(answer_b, 'claim'))
    assert a not in refs
    b, = [c['id'] for c in answer_b['source_snapshot']['claims']
          if c['id'] in refs and c['value'] == 180 and c['target'].get('statistic') == 'sum']
    reply_a, = [m['reply_id'] for m in load_session(loop.session_id)['messages']
                if m.get('answer_ref', {}).get('answer_id') == answer_a['answer_id']]
    if partial_first:
        assert 'reply_id=' + reply_a in answer_b['body']
    reply_b, = [m['reply_id'] for m in load_session(loop.session_id)['messages']
                if m.get('answer_ref', {}).get('answer_id') == answer_b['answer_id']]

    receipts = tuple(r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset')
    third = ContinueMain()
    history = load_canonical_history(loop.session_id)
    compacted = loop.compact_context(history.messages, loop._compact_state, token_threshold=0)
    assert loop._compact_state.has_compacted and len(compacted) < len(history.messages)
    save_session(compacted, loop.session_id, merge_protect=False, expected_history_revision=history.revision,
                 expected_history_sha256=history.sha256)
    session_id = loop.session_id

    def cold_continue():
        manager = AgentManager(client_factory=lambda **_: third, auxiliary_client_factory=lambda: third)
        cold = manager.get_or_create(session_id)
        declare_review_original(cold,original='好的，继续。')
        cold.run_turn_structured('好的，继续。')
        return cold

    loop = Context().run(cold_continue)
    state = loop.context.analysis_state
    answer_c = read_answer(loop.session_id, state.accepted_answers[-1])
    carried = {row['answer_id']: {ref for refs in row['products'].values() for ref in refs}
               for req in answer_c['source_snapshot']['requirements'] for row in req.get('prior_deliveries', ())}
    assert a in carried.get(answer_a['answer_id'], set())
    assert b in carried[answer_b['answer_id']]
    assert all('reply_id=' + reply in answer_c['body'] for reply in (reply_a, reply_b))
    assert not published_refs(answer_c, 'claim')
    assert tuple(r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset') == receipts
    saved, = [m for m in load_session(loop.session_id)['messages']
              if m.get('answer_ref') == state.accepted_answers[-1]]
    assert _cold_refresh_export(cfg, loop.session_id, saved, answer_c)['export_sha256']


@pytest.mark.parametrize('selected_missing', [False, True], ids=['exact-option', 'stale-accepted-answer'])
def test_same_title_rewrite_restores_exact_card_and_only_reads_selected_answer(engine, tmp_path, monkeypatch, selected_missing):
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response, ToolCall
    from tests.support.execution_authorization import authorization_response, is_authorization_request
    from tests.support.publication_runtime import published_refs
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_shared_contract_normal_chains import _app, _answer, _events

    loop, cfg = engine
    seed(loop)
    sid = loop.session_id
    state = loop.context.analysis_state
    for request, arguments in (
        ('订单复盘，请报告 orders 的记录数。', {'name':'orders', 'record_count':True, 'sum_columns':[]}),
        ('订单复盘，请报告 orders 的 amount 合计。', {'name':'orders', 'record_count':False, 'sum_columns':['amount']}),
    ):
        loop.client = loop.auxiliary_llm_client = DirectMain('describe_dataset', arguments)
        declare_review_original(loop,original=request)
        loop.run_turn_structured(request)
    refs = deepcopy(state.accepted_answers)
    assert len(refs) == 2
    selected, other = refs
    receipt_ids = [r['id'] for r in state.tool_receipts]
    original = read_answer(sid, selected)
    original_bytes = [(cfg.sessions_resolved / sid / ref['path']).read_bytes() for ref in refs]
    prompt = '请把那份订单复盘正式答复改成业务负责人表述。'

    class Rewrite(ContinueMain):
        def __init__(self):
            super().__init__(bind=False)
            self.material = []
            self.authorizations = []
            self.selections = 0

        def chat(self, messages, system='', tools=None, **kwargs):
            if is_authorization_request(tools):
                request = json.loads(messages[-1]['content'])
                self.authorizations.append(request)
                return authorization_response(request, permitted=(), answer_id=selected['answer_id'])
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                if material := view.get('rewrite_material'):
                    self.material.append(material)
                    return Response(tool_calls=[ToolCall('choice_terminal', 'submit_answer', {'content': [
                        {'purpose':'interpretation', 'text':'给业务负责人核对当时快照和原有口径。'}]})])
                self.selections += 1
                return Response(tool_calls=[ToolCall('same_title', 'submit_answer', {
                    'source_answers': [slot for slot, aid in view['answer_slots'].items()
                                       if aid in {selected['answer_id'], other['answer_id']}],
                    'scope':'turn', 'audience':'business', 'content':[]})])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    model, captured = Rewrite(), []
    model.review_originals.add(prompt)
    model.review_originals.update({'订单复盘，请报告 orders 的记录数。','订单复盘，请报告 orders 的 amount 合计。'})
    model.review_texts.add('给业务负责人核对当时快照和原有口径。')
    def app_and_manager():
        client = fixed_client(model, captured)
        return _app(client, client.for_purpose())

    def open_card():
        app, _ = app_and_manager()
        with app.test_client() as http:
            events = _events(http.post('/api/chat', json={'session_id':sid, 'message':prompt}))
            card, = [event for name,event in events if name == 'suspended']
            return card

    card = Context().run(open_card)
    assert {o['value'] for o in card['options']} == {r['answer_id'] for r in refs}
    assert len({o['label'] for o in card['options']}) == 2
    assert not model.authorizations and not model.material and model.selections == 1

    def cold_confirm():
        app, manager = app_and_manager()
        with app.test_client() as http:
            current = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
            assert current['confirmation_id'] == card['confirmation_id'] and current['options'] == card['options']
            resume = {'session_id':sid, 'confirmation_id':card['confirmation_id'], 'expected_version':card['version'],
                      'user_response':selected['answer_id'], 'idempotency_key':'same-title-original'}
            invalid = dict(resume, user_response='a-third-answer', idempotency_key='forged-option')
            refused = _events(http.post('/api/chat/resume', json=invalid))
            assert [row['status'] for name,row in refused if name == 'turn_end'] == ['failed']
            assert http.get('/api/sessions/' + sid).get_json()['active_confirmation'] == current
            assert not model.authorizations and not model.material
            if selected_missing:
                from pathlib import Path
                selected_path = cfg.sessions_resolved / sid / selected['path']
                read_bytes = Path.read_bytes
                def read_without_selection(path):
                    if path == selected_path:
                        raise FileNotFoundError(path)
                    return read_bytes(path)
                with monkeypatch.context() as missing:
                    missing.setattr(Path, 'read_bytes', read_without_selection)
                    rejected = _events(http.post('/api/chat/resume', json=resume))
                assert [row['status'] for name,row in rejected if name == 'turn_end'] == ['failed']
                current_loop = manager.get(sid)
                stored = confirmation_runtime.confirmation_service(current_loop).get(sid, card['confirmation_id'])
                assert stored.status.value == 'expired' and stored.response is None
                assert current_loop.context.analysis_state.accepted_answers == refs
                assert [r['id'] for r in current_loop.context.analysis_state.tool_receipts] == receipt_ids
                return None
            events = _events(http.post('/api/chat/resume', json=resume))
            current_loop, saved, answer = _answer(http, manager, sid, events)
            duplicate = _events(http.post('/api/chat/resume', json=resume))
            assert [row['reply_id'] for name,row in duplicate if name == 'turn_end'] == [saved['reply_id']]
            assert len(current_loop.context.analysis_state.accepted_answers) == 3
            assert [r['id'] for r in current_loop.context.analysis_state.tool_receipts] == receipt_ids
            return answer

    answer = Context().run(cold_confirm)
    assert [(cfg.sessions_resolved / sid / ref['path']).read_bytes() for ref in refs] == original_bytes
    if selected_missing:
        assert answer is None and not model.authorizations and not model.material
        return
    authorization, = model.authorizations
    material, = model.material
    assert model.selections == 1 and material['answer_id'] == original['answer_id'] and material['body'] == original['body']
    assert authorization['rewrite_confirmation']['response'] == selected['answer_id']
    assert authorization['proposed_rewrite']['answer_ref'] == selected
    assert [row['answer_ref']['answer_id'] for row in authorization['prior_requests']] == [selected['answer_id']]
    assert published_refs(answer, 'claim') == published_refs(original, 'claim')
    (tmp_path / 'same-title-wire.json').write_text(json.dumps({'card':card, 'authorization':authorization,
        'answer_id':answer['answer_id'], 'wire':captured}, ensure_ascii=False), encoding='utf-8')


def test_far_exact_rewrite_and_wrong_authorization_use_the_same_canonical_boundary(engine, tmp_path):
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response, ToolCall
    from data_agent.session.history import load_canonical_history, save_session
    from data_agent.web.agent_manager import AgentManager
    from tests.support.execution_authorization import authorization_response, is_authorization_request
    from tests.support.publication_runtime import published_refs

    loop, cfg = engine
    seed(loop)
    first_prompt = '订单复盘，请报告 orders 的 amount 合计。'
    other_prompt = '订单复盘，请报告 orders 的记录数。'
    first = DirectMain('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})
    other = DirectMain('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []})
    state = loop.context.analysis_state
    original_refs = []
    for prompt, model in ((first_prompt, first), (other_prompt, other)):
        loop.client = loop.auxiliary_llm_client = model
        before = len(state.accepted_answers)
        declare_review_original(loop,original=prompt)
        result = loop.run_turn_structured(prompt)
        assert len(state.accepted_answers) == before + 1 and not result.execution_notice
        original_refs.append(deepcopy(state.accepted_answers[-1]))
    first_ref, other_ref = original_refs
    original = read_answer(loop.session_id, first_ref)
    assert {c['value'] for c in original['source_snapshot']['claims']
            if c['id'] in published_refs(original, 'claim')} == {180}
    filler = ContinueMain(bind=False)
    filler.terminal_content = [{'purpose': 'knowledge', 'text': '宜用清单记录问题和负责人。'}]
    loop.client = loop.auxiliary_llm_client = filler
    for word in '甲乙丙丁戊己庚辛壬':
        declare_review_original(loop,original=f'假设有团队{word}，如何记录待解决问题？')
        loop.run_turn_structured(f'假设有团队{word}，如何记录待解决问题？')
    history = load_canonical_history(loop.session_id)
    compacted = loop.compact_context(history.messages, loop._compact_state, token_threshold=0)
    assert loop._compact_state.has_compacted and len(compacted) < len(history.messages)
    save_session(compacted, loop.session_id, merge_protect=False, expected_history_revision=history.revision,
                 expected_history_sha256=history.sha256)
    sid = loop.session_id
    before_receipts = deepcopy(state.tool_receipts)
    source_bytes = (cfg.sessions_resolved / sid / first_ref['path']).read_bytes()

    class Rewrite(ContinueMain):
        def __init__(self, case):
            super().__init__(bind=False)
            self.case = case
            self.c14 = []
            self.material = []
            self.source_selections = []

        def chat(self, messages, system='', tools=None, **kwargs):
            if is_authorization_request(tools):
                request = json.loads(messages[-1]['content'])
                self.c14.append(request)
                selected = None if self.case == 'ambiguous' else first_ref['answer_id']
                return authorization_response(request, permitted=(), answer_id=selected)
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                if self.c14:
                    return Response(text='')
                ref = other_ref if self.case == 'wrong' else first_ref
                slot, = [k for k, aid in view['answer_slots'].items() if aid == ref['answer_id']]
                offered = next(row for row in view['reusable_answers'] if row['answer_id'] == ref['answer_id'])
                if self.case != 'ambiguous':
                    assert offered['original_requests'] == []  # Closed metadata for a far answer.
                self.source_selections.append(ref['answer_id'])
                from tests.support.rewrite_author import supplied_material, rewrite_response
                if self.case=='exact':self.material.append(supplied_material(view,messages,slot))
                return rewrite_response(view,source_answer=slot,scope='turn',audience='business',
                    content=[{'purpose':'interpretation','text':'给业务负责人核对当时快照，金额单位仍待确认。'}],
                    call_id='far_submit')
            return super().chat(messages, system=system, tools=tools, **kwargs)

    for case, prompt in (
        ('wrong', '请把早先第一份计算金额合计的正式答复改成业务负责人表述。'),
        ('ambiguous', '请把那份订单复盘正式答复改成业务负责人表述。'),
        ('exact', '请把早先第一份计算金额合计的正式答复改成业务负责人表述。'),
    ):
        model = Rewrite(case)

        def cold_run():
            manager = AgentManager(client_factory=lambda **_: model, auxiliary_client_factory=lambda: model)
            cold = manager.get_or_create(sid)
            count = len(cold.context.analysis_state.accepted_answers)
            declare_review_original(cold,original=prompt)
            events = list(cold.stream_turn(prompt))
            return cold.context.analysis_state, count, events

        state, count, events = Context().run(cold_run)
        assert state.tool_receipts == before_receipts
        assert len(model.source_selections) == len(model.c14) == 1
        (tmp_path / (case + '.json')).write_text(json.dumps({
            'authorization': model.c14, 'material': model.material, 'events': events,
        }, ensure_ascii=False), 'utf-8')
        if case == 'exact':
            assert len(state.accepted_answers) == count + 1
            material, = model.material
            assert material['answer_id'] == first_ref['answer_id'] and material['body'] == original['body']
            answer = read_answer(sid, state.accepted_answers[-1])
            assert set(published_refs(answer, 'claim')) == set(published_refs(original, 'claim'))
        else:
            assert not model.material and len(state.accepted_answers) == count
            assert any(event.get('code') == 'execution_reference_unresolved' for event in events)
        assert (cfg.sessions_resolved / sid / first_ref['path']).read_bytes() == source_bytes


def test_exact_rewrite_loads_only_the_selected_answer_and_preserves_original_products(engine, monkeypatch):
    from data_agent.agent.publication import deliveries, runtime
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import NativeRewriteModel, published_refs
    from data_agent.llm.client import Response
    loop, _ = engine
    seed(loop)
    first = DirectMain('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']})
    loop.client = loop.auxiliary_llm_client = first
    declare_review_original(loop,original='报告orders记录数和amount合计。')
    loop.run_turn_structured('报告orders记录数和amount合计。')
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    old = read_answer(loop.session_id, reference)
    receipts = deepcopy(state.tool_receipts)
    class Rewrite(NativeRewriteModel):
        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                assert all('body' not in row for row in view['reusable_answers'])
                from tests.support.rewrite_author import supplied_material
                call, = response.tool_calls
                assert call.name == 'submit_answer'
                material=supplied_material(view,messages,call.arguments['source_answer'])
                assert material['answer_id']==old['answer_id'] and material['body']==old['body']
                call.arguments['content'] = [{'purpose':'interpretation',
                    'text':'以下保留原始数值、来源、单位及描述性证据边界。'}]
            return response

        def review_live(self, view):
            self.validate_review_input(view)
            self.audit_requests.append(deepcopy(view))
            decisions = {slot:({'disposition':'accept','relation':'unresolved','limitations':[],
                'reason':'独立作者核候选边界保留。'} if part['kind']=='hypothesis' else
                {'disposition':'accept','reason':'独立作者核原产品与描述性边界保留。'})
                for slot,part in view['parts'].items()}
            return Response(text=json.dumps({'command':'submit_review','decisions':decisions}))
    model = Rewrite()
    model.review_texts.add('以下保留原始数值、来源、单位及描述性证据边界。')
    loop.client = loop.auxiliary_llm_client = model
    snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn
    in_commit, commit_projections, selected_baselines = [], [], []
    commit = runtime._commit
    catalogue = deliveries.catalogue
    baselines = _owner_data_agent_agent_publication_answer_source.answer_baselines

    def observed_baselines(*args, **kwargs):
        if kwargs.get('answer_id') == old['answer_id']:
            selected_baselines.append('selection')
        if old['answer_id'] in (kwargs.get('reused') or {}):
            assert kwargs['reused'][old['answer_id']]['body'] == old['body']
            selected_baselines.append('reuse')
        return baselines(*args, **kwargs)

    def observed_commit(*args):
        in_commit.append(True)
        try:
            return commit(*args)
        finally:
            in_commit.pop()

    def observed_snapshot(*args, **kwargs):
        if in_commit:
            commit_projections.append(kwargs)
        return snapshot(*args, **kwargs)

    def observed_catalogue(*args, **kwargs):
        if in_commit:
            commit_projections.append('catalogue')
        return catalogue(*args, **kwargs)

    monkeypatch.setattr(runtime, '_commit', observed_commit)
    monkeypatch.setattr(_owner_data_agent_agent_publication_answer_source, 'answer_baselines', observed_baselines)
    monkeypatch.setattr(_owner_data_agent_agent_publication_snapshots, 'snapshot_for_turn', observed_snapshot)
    monkeypatch.setattr(deliveries, 'catalogue', observed_catalogue)
    declare_review_original(loop,original='以简明方式保留原结果、单位和来源。')
    loop.run_turn_structured('以简明方式保留原结果、单位和来源。')
    assert not commit_projections
    assert selected_baselines[-2:] == ['selection', 'reuse']
    current = read_answer(loop.session_id, state.accepted_answers[-1])
    assert current['answer_id'] != old['answer_id']
    assert all(o['status']=='answered' for o in current['requirement_outcomes']), current['issues']
    assert set(published_refs(current,'claim')) == set(published_refs(old,'claim'))
    assert state.tool_receipts[:len(receipts)] == receipts and len(model.audit_requests)==1
    assert state.tool_receipts == receipts
    assert read_answer(loop.session_id, reference) == old


@pytest.mark.parametrize('complete', [False, True])
def test_explicit_read_reopens_only_complete_current_evidence(engine, complete):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    first = DirectMain('describe_dataset', {'name':'orders','record_count':True,'sum_columns':['amount']})
    loop.client = loop.auxiliary_llm_client = first
    declare_review_original(loop,original='报告orders记录数和amount合计。')
    loop.run_turn_structured('报告orders记录数和amount合计。')
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    old = read_answer(loop.session_id, reference)
    receipt, = [r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    path, sha = receipt['detail_ref']['path'], receipt['detail_ref']['sha256'].removeprefix('sha256:')
    from data_agent.agent.publication.answer_references import build_reference_catalog
    old_catalog = build_reference_catalog(old['source_snapshot']['claims'])
    unoffered = next(ref for ref, row in old_catalog.items() if row.get('value') == 180 and row.get('path') == [])
    actions = [('continue_analysis', {}), ('read_file', {'path':path,'expected_sha256':sha,'max_chars':80})]
    if complete:
        actions += [('read_file', {'path':path,'expected_sha256':sha,'offset':80,'max_chars':2000})]
    class ReadMain(_NativeProductModel):
        def __init__(self):
            super().__init__('',None,None,None,[],actions,product_filters=[],
                terminal_content=[{'purpose':'interpretation','text':'原合计为180。'}],
                expected_root_kind='explanation',authorization_permissions=('continue_analysis','read_file'))
            self.views=[]
        def chat(self,messages,system='',**kwargs):
            repair=next((t for t in kwargs.get('tools',[]) if 'repair_of' in t['parameters'].get('properties',{})),None)
            if repair is not None and not complete:
                from data_agent.llm.client import Response, ToolCall
                p=repair['parameters']['properties']
                return Response(tool_calls=[ToolCall('one_local_repair','submit_answer',{
                    'repair_of':p['repair_of']['const'],'replacements':[
                        {'part_id':pid,'content':{'purpose':'limitation','text':'原证据未完整读取，本轮不发布原合计的数值说明。'}}
                        for pid in p['replacements']['items']['properties']['part_id']['enum']]})])
            response=super().chat(messages,system=system,**kwargs)
            if '</accepted_answer_contract>\n' not in system:
                return response
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1]); self.views.append(view)
            for call in response.tool_calls:
                if call.name=='submit_answer' and not complete:
                    assert unoffered not in _current_answer_references(view)
                    call.arguments = {'content':[{'purpose':'interpretation','runs':[{'ref':unoffered}]}]}
                if call.name=='submit_answer' and complete:
                    ids={p['ref'] for p in model_product_slots(view).values() if p['kind']=='claim'
                         and p.get('target',{}).get('statistic')=='sum' and p['target'].get('metric')=='amount'}
                    references=[ref for ref,row in _current_answer_references(view).items() if row.get('claim_id') in ids
                                and row.get('path')==[] and row.get('value')==180]
                    assert len(references)==1
                    call.arguments={'content':[{'purpose':'interpretation','runs':[
                        {'text':'原合计为'},{'ref':references[0]},
                        {'text':'，来自原数据全表的描述性求和，不表示因果。'}]}]}
            return response
    model=ReadMain()
    model.authorization_files=[{'path':path,'sha256':'sha256:'+sha}]
    declare_review_original(model, original='报告orders记录数和amount合计。')
    model.review_texts.update({'原合计为180，来自原数据全表的描述性求和，不表示因果。',
        '原证据未完整读取，本轮不发布原合计的数值说明。'})
    model.expected_result_available=complete
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='请解释原amount合计的来源，不重新计算。')
    loop.run_turn_structured('请解释原amount合计的来源，不重新计算。')
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert answer['answer_id'] != old['answer_id']
    assert len([r for r in state.tool_receipts if r['tool_name']=='read_file']) == (2 if complete else 1)
    assert len([r for r in state.tool_receipts if r['tool_name']=='describe_dataset'])==1
    assert len(model.audit_requests) == 1
    if not complete:assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    original_ids={c['id'] for c in old['source_snapshot']['claims']}
    viewed=[{c[0] for c in v['claims']} & original_ids for v in model.views]
    assert not viewed[0]
    if not complete:assert not any(viewed)
    assert bool(viewed[-1]) is complete
    if complete:
        assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['issues']
        assert '180' in answer['body']
    else:
        current=next(r for r in answer['source_snapshot']['requirements']
                     if r.get('source_request')=='请解释原amount合计的来源，不重新计算。')
        assert next(o for o in answer['requirement_outcomes'] if o['requirement_id']==current['id'])['status']!='answered'
    assert read_answer(loop.session_id,reference)==old


@pytest.mark.parametrize('chart_purpose', ['exploratory', 'evidence'])
def test_original_m03_six_sources_survive_discovery_compaction_and_short_followup(engine, monkeypatch, tmp_path, chart_purpose):
    import hashlib
    from io import BytesIO
    from pathlib import Path
    from zipfile import ZipFile
    from data_agent.agent.compact import micro_compact
    from data_agent.agent.publication.answer_source import provided_outputs
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session, stage_bound_uploads
    from plotly.graph_objects import Figure
    loop, cfg = engine
    def png_unavailable(*args, **kwargs):
        raise OSError('Optional PNG unavailable; actual HTML is required.')
    monkeypatch.setattr(Figure, 'to_image', png_unavailable)
    sealed = Path('artifacts/n2-convergence-20261104-r1')
    manifest = {r['path']: r for r in json.loads((sealed/'real-originals-manifest.json').read_text('utf-8'))}
    matrix = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M03']
    uploads = []
    with ZipFile(sealed/'real-originals.zip') as archive, create_app().test_client() as http:
        for filename in matrix['fixtures']:
            member = 'fixtures/'+filename
            raw = archive.read(member)
            assert hashlib.sha256(raw).hexdigest() == manifest[member]['sha256']
            ticket = http.post('/api/upload', data={'file': (BytesIO(raw), filename)})
            assert ticket.status_code == 200
            assert ticket.get_json()['sha256'] == 'sha256:' + manifest[member]['sha256']
            uploads.append(ticket.get_json())
    turn_context = stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, uploads))
    names = [Path(f).stem for f in matrix['fixtures']]
    actions = [('tool_search', {'keyword':'create_chart'}), ('tool_search', {'keyword':'compare_periods'})]
    from tests.test_n2_publication_simplification import comparison_registration
    actions.append(comparison_registration(names, matrix['prompts'][0]))
    actions += [('compare_periods', {'name':name,'date_col':'date','metrics':['amount'],
        'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02',
        **({'dimensions':'source'} if chart_purpose == 'exploratory' else {})}) for name in names]
    actions += [('create_chart', {'data':name,'chart_type':'bar','x_col':'date','y_col':'amount',
        'title':name, 'purpose':chart_purpose,'scale_mode':'raw'}) for name in names]
    class SixSourceMain(_NativeProductModel):
        def chat(self, messages, system='', **kwargs):
            # Separate native calculation and chart batches so the normal
            # between-response compaction boundary is actually exercised.
            charts = []
            if (chart_purpose == 'evidence' and '</accepted_answer_contract>\n' in system
                    and self.actions and self.actions[0][0] != 'create_chart'):
                start = next((i for i, (name, _) in enumerate(self.actions) if name=='create_chart'), None)
                if start is not None:
                    charts, self.actions = self.actions[start:], self.actions[:start]
            response = super().chat(messages, system=system, **kwargs)
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            if system == INSTRUCTIONS and chart_purpose == 'exploratory':
                # Original six-formal-chart oracle: a fixed accept is not a
                # semantic witness. Keep the original negative in the same
                # denominator and send its independent gap via the one review.
                q=json.loads(messages[-1]['content'])
                assert not any(p['kind']=='artifact' for p in q['products'].values())
                assert len(q['unpublished_artifacts'])==6
                raw=json.loads(response.text)
                for slot,part in q['parts'].items():
                    if part['kind']=='request':raw['decisions'][slot]={'disposition':'gap','reason':'缺少六个来源各自的正式图表；探索产物不抵正式交付。'}
                from data_agent.llm.client import Response
                return Response(text=json.dumps(raw,ensure_ascii=False))
            for call in response.tool_calls:
                if call.name == 'submit_answer':
                    offered = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                    call.arguments['products']=[slot for slot,row in model_product_slots(offered).items()
                        if row.get('members') or row['kind']=='artifact']
            self.actions.extend(charts)
            return response
    permitted = ('start_analysis', 'compare_periods', 'create_chart')
    first = SixSourceMain('', None, None, None, [], actions, terminal_content=[],
        product_filters=[], expected_root_kind='result', batch_actions=True,
        authorization_permissions=permitted)
    first.coalesce_tools = {'start_analysis', 'compare_periods', 'create_chart'}
    loop.client = loop.auxiliary_llm_client = first
    original_prepare = loop._prepare_provider_request
    compacted_search = []
    running_charts = []
    def compact_discovery(receipts):
        if not compacted_search and sum(r['tool_name']=='compare_periods' for r in receipts)==6:
            assert not any(r['tool_name']=='create_chart' for r in receipts)
            micro_compact(loop.session_id, loop.messages, provided=provided_outputs(loop))
            compacted_search.extend(deepcopy(m) for m in loop.messages if m.get('name')=='tool_search'
                and m.get('content','').startswith('[Compacted:'))
            assert compacted_search
            assert 'create_chart' in loop.context.turn_state.discovered_tools

    if chart_purpose == 'exploratory':
        # Its concrete chart slots travel with the comparisons in the sole
        # C14. The scheduler still reaches each chart after those receipts.
        invoke = loop._invoke_tool

        def observe_invoke(call, *args, **kwargs):
            if call.name == 'create_chart':
                compact_discovery(loop.context.analysis_state.tool_receipts)
            return invoke(call, *args, **kwargs)

        monkeypatch.setattr(loop, '_invoke_tool', observe_invoke)

    def prepare():
        receipts = loop.context.analysis_state.tool_receipts
        if chart_purpose == 'evidence':
            compact_discovery(receipts)
        if not running_charts and sum(r['tool_name']=='create_chart' for r in receipts)==6:
            from data_agent.agent.workbench_view import build_workbench_view
            from data_agent.agent.request_context import current_request_root
            state = loop.context.analysis_state
            root = current_request_root(state, loop.messages)
            results = build_workbench_view(state, current_request=root)['current_results']
            assert not any(row.get('reply_artifacts') for row in results)
            from data_agent.agent.publication.products import collect_products
            running_charts.extend(collect_products(state,loop.session_id)[1])
            assert len(running_charts)==6 and not state.accepted_answers
        return original_prepare()
    monkeypatch.setattr(loop, '_prepare_provider_request', prepare)
    declare_review_original(loop,original=matrix['prompts'][0])
    events = list(loop.stream_turn(matrix['prompts'][0], turn_context=turn_context))
    assert not [e for e in events if e['type'] in {'error','suspended'}], events
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    old = read_answer(loop.session_id, reference)
    assert (all(r['status']=='answered' for r in old['requirement_outcomes'])
            if chart_purpose=='evidence' else any(r['status']!='answered' for r in old['requirement_outcomes'])), old['issues']
    assert old['audit_status']=='reviewed' and len(first.audit_requests)==1
    assert compacted_search and len(old['artifact_refs']) == (6 if chart_purpose=='evidence' else 0)
    if chart_purpose=='evidence':
        assert {a['id']: a['sha256'] for a in running_charts} == {a['id']: a['sha256'] for a in old['artifact_refs']}
        assert all(a['target']['chart_binding']['publication_level']=='result_bound' for a in old['artifact_refs'])
    else:
        assert all(a['target']['chart_binding']['publication_level']=='exploratory' for a in running_charts)
    chart_searches = [r for r in state.tool_receipts if r['tool_name']=='tool_search'
                     and r['arguments'].get('keyword')=='create_chart']
    assert len(chart_searches)==1
    assert len([r for r in state.tool_receipts if r['tool_name']=='compare_periods'])==6
    published = {t['ref'] for t in old['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    for number in range(1,7):
        claims = [c for c in old['source_snapshot']['claims'] if c['id'] in published
                  and c['target'].get('dataset') == f'M03-source-{number}'
                  and c['target']['business_product']['kind']=='measurement']
        # The original asks for both amounts, changes and counts. The shared
        # comparison table carries those cells; calendar-day metadata need not
        # be independently selected as ten additional scalar blocks.
        all_measurements = [c for c in old['source_snapshot']['claims']
            if c['target'].get('dataset') == f'M03-source-{number}'
            and c['target'].get('business_product', {}).get('kind') == 'measurement']
        assert sorted(c['value'] for c in all_measurements)==sorted([number*10.,number*11.,number*1.,10.,1,1,1,1,2,2])
        assert all(c['id'] in published for c in claims)
        table, = [c for c in old['source_snapshot']['claims'] if c['id'] in published
            and c['target'].get('dataset') == f'M03-source-{number}'
            and c['target'].get('business_product', {}).get('parameters', {}).get('comparison_output') == 'comparison']
        from data_agent.agent.publication.presentation_scope import complete_comparison_metrics
        metric = complete_comparison_metrics(table, old['source_snapshot']['claims'])['amount']
        assert [metric[k] for k in ('period_a','period_b','diff','change_pct')] == [number*10.,number*11.,number*1.,10.]
        assert [metric['observation'][k]['source_rows'] for k in ('period_a','period_b')] == [1,1]
        assert sum(line.startswith(f'来源与口径：M03-source-{number}') for line in old['body'].splitlines()) == 1
    session = cfg.sessions_resolved/loop.session_id
    originals = {p.relative_to(session).as_posix():p.read_bytes() for p in session.joinpath('charts').iterdir() if p.is_file()}
    assert len([n for n in originals if n.endswith('.html')])==6
    receipts = deepcopy(state.tool_receipts)
    assert all(r.get('product_ref') for r in receipts if r['tool_name']=='compare_periods')
    if chart_purpose == 'evidence':
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.contracts import ContractError
        from data_agent.tools.visualization import verify_chart_product_evidence

        assert not state.evidence_records
        producers = {r['arguments']['name']: r for r in receipts if r['tool_name'] == 'compare_periods'}
        chart_metadata = [json.loads(raw) for name, raw in originals.items() if name.endswith('.json')]
        for metadata in chart_metadata:
            ref, = metadata['evidence_ids']
            proof = metadata['evidence_products'][ref]
            assert metadata['purpose'] == 'evidence'
            assert proof['receipt_ids'] == [producers[metadata['dataset']]['id']]
        original = chart_metadata[0]
        wrong_source = dict(original, dataset=chart_metadata[1]['dataset'])
        other = next(r for r in receipts if r['tool_name'] == 'create_chart'
                     and r['arguments']['data'] == original['dataset'])
        wrong_result = dict(original, result_binding={'receipt_id': other['id'],
            'result_sha256': other['structured_result_sha256']})
        with use_agent_context(loop.context):
            verify_chart_product_evidence(loop.context, original)
            for invalid in (wrong_source, wrong_result):
                with pytest.raises(ContractError) as rejected:
                    verify_chart_product_evidence(loop.context, invalid)
                assert rejected.value.code == 'chart_evidence_binding_mismatch'
    from data_agent.tools import eda
    def no_reaggregation(*args, **kwargs):
        raise AssertionError('Completed original comparison was recalculated.')
    monkeypatch.setattr(eda, '_period_comparison_result', no_reaggregation)
    class CoveredFollowup(ContinueMain):
        def chat(self, messages, system='', **kwargs):
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                assert not any(row.get('text', '').endswith('.csv')
                               for row in _current_answer_references(view).values())
            response=super().chat(messages, system=system, **kwargs)
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            if system==INSTRUCTIONS and chart_purpose=='exploratory':
                q=json.loads(messages[-1]['content']);raw=json.loads(response.text)
                assert not any(p['kind']=='artifact' for p in q['products'].values())
                for slot,p in q['parts'].items():
                    if p['kind']=='request':raw['decisions'][slot]={'disposition':'gap','reason':'原问的六正式图仍未交付，不能沿旧部分事实升级完成。'}
                from data_agent.llm.client import Response
                return Response(text=json.dumps(raw,ensure_ascii=False))
            return response

    follow = CoveredFollowup()
    follow.review_originals.update(first.review_originals)
    follow.review_proposals.update(first.review_proposals)
    # The continuation has no authored prose. The new original still gets
    # one review against the exact selected historical delivery.
    follow.terminal_content = []
    loop.client = loop.auxiliary_llm_client = follow
    declare_review_original(loop,original=matrix['prompts'][1])
    loop.run_turn_structured(matrix['prompts'][1])
    latest = read_answer(loop.session_id, state.accepted_answers[-1])
    assert (all(r['status']=='answered' for r in latest['requirement_outcomes'])
            if chart_purpose=='evidence' else any(r['status']!='answered' for r in latest['requirement_outcomes'])), latest['issues']
    assert follow.calls == ['continue_analysis']
    assert state.tool_receipts[:len(receipts)] == receipts
    assert [r['tool_name'] for r in state.tool_receipts[len(receipts):]] == ['continue_analysis']
    if chart_purpose=='evidence':
        review, = follow.audit_requests
        carried, = review['historical_delivery']
        assert carried['answer_id'] == reference['answer_id']
        assert sum(review['products'][slot]['kind'] == 'artifact' for slot in carried['products']) == 6
        assert all(not v['claims'] and not model_product_slots(v) and 'reusable_products' not in v for v in follow.views)
        assert latest['audit_status']=='reviewed'
        original_reply=next(m['reply_id'] for m in loop.messages if m.get('answer_ref')==reference)
        assert '/?session_id='+loop.session_id+'&reply_id='+original_reply in latest['body']
    else:
        assert follow.audit_requests and latest['audit_status']=='reviewed'
        assert not latest['artifact_refs']
    before = len(loop.messages)
    from data_agent.session.history import load_canonical_history, save_session
    saved_history = load_canonical_history(loop.session_id)
    compacted = loop.compact_context(saved_history.messages, loop._compact_state, token_threshold=0)
    assert loop._compact_state.has_compacted and len(compacted) < before
    save_session(compacted, loop.session_id, merge_protect=False,
                 expected_history_revision=saved_history.revision, expected_history_sha256=saved_history.sha256)
    loop.messages[:] = load_canonical_history(loop.session_id).messages
    loop._last_jsonl_idx = len(loop.messages)
    from data_agent.session.public_messages import public_messages
    saved = load_session(loop.session_id)
    message = next(m for m in public_messages(saved['messages'], loop.session_id) if m.get('answer_ref')==reference)
    assert message['content']==old['body'] and read_answer(loop.session_id, reference)==old
    assert {n:(session/n).read_bytes() for n in originals} == originals
    exported = export_assistant_reply(loop.session_id, format='markdown', reply_id=message['reply_id'],
                                      title='Original six sources', include_charts=True)
    assert not exported.get('error'), exported
    from tests.test_shared_contract_normal_chains import _cold_refresh_export
    cold = _cold_refresh_export(cfg, loop.session_id, message, old)
    assert cold['export']['status'] == 'exported'
    (tmp_path/'actual-followup-requests.json').write_text(json.dumps({
        'main_views':follow.views,'messages':follow.sent_messages,'review':follow.audit_requests,
        'old_answer':reference,'new_answer':state.accepted_answers[-1],
        'chart_sha256':{n:hashlib.sha256(raw).hexdigest() for n,raw in originals.items()},'export':exported,
        'cold_export_sha256':cold['export_sha256']},
        ensure_ascii=False,indent=2),encoding='utf-8')
