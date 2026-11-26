"""C19 domain proof uses actual tickets, canonical frames and confirmation events.

These are bounded host-contract tests. They do not certify natural model
semantics or replace the independent HTTP/SDK acceptance chain.
"""
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication import runtime as _publication_owner
from copy import deepcopy
import io
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel, kernel_request_frame, native_tool_receipt


def binding_case(engine, tmp_path, upload_count=1, permitted=("ask_user_question", "reload_data", "replace_current_analysis_source"), user=None, build_card=True, filename=None):
    """Real old objects/answers and HTTP-uploaded tickets; no supplied success proof."""
    from data_agent.web.app import create_app
    from data_agent.session.uploads import (bind_uploads_to_session, build_upload_object_binding_candidate,
                                                   stage_bound_uploads)
    loop, cfg = engine
    amounts = {'m06_promo':10, 'other':20}
    initial = list(amounts) if upload_count == 2 else ['m06_promo']
    app = create_app()
    with app.test_client() as http:
        old_tickets = []
        for name in amounts:
            response = http.post('/api/upload', data={'file': (io.BytesIO(
                f'amount\n{amounts[name]}\n'.encode()), f'{name}.csv')})
            assert response.status_code == 200
            old_tickets.append(response.get_json())
    stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, old_tickets))
    actions = [('load_data', {'source':'upload:'+ticket['upload_id'], 'name':ticket['filename'].removesuffix('.csv')}) for ticket in old_tickets]
    actions.append(('start_analysis', {'datasets': initial}))
    actions += [('describe_dataset', {'name': name, 'record_count': False, 'sum_columns': ['amount']}) for name in initial]
    model = _NativeProductModel('', None, None, None, [], actions, expected_root_kind='result',
        terminal_content=[], product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}],
        authorization_permissions=('tool_search', 'load_data', 'start_analysis', 'describe_dataset'), batch_actions=True)
    model.coalesce_tools = {'start_analysis', 'describe_dataset'}
    loop.client = loop.auxiliary_llm_client = model
    request = '载入 m06_promo.csv 为 m06_promo，载入 other.csv 为 other。' + ''.join(
        f'分析 {name}.csv。统计 {name}.csv 的 amount 合计。' for name in initial)
    declare_review_original(loop, original=request)
    original = loop.run_turn_structured(request)
    assert original.content and len(loop.context.analysis_state.accepted_answers) == 1
    from data_agent.agent.publication.accepted_answers import read_answer
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[0])
    selected = {p['ref'] for p in answer['render_trace'] if p['kind'] == 'claim' and p['disposition'] == 'accepted'}
    sums = [c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in selected]
    assert sorted(sums) == ([10, 20] if upload_count == 2 else [10])
    with app.test_client() as http:
        references = [http.post('/api/upload', data={'file': (io.BytesIO(
            ('amount\n' + str(100 * (index + 1)) + '\n').encode()), filename if filename else 'new-' + str(index) + '.csv')},
            content_type='multipart/form-data').get_json() for index in range(upload_count)]
    tickets = bind_uploads_to_session(loop.session_id, references)
    stage_bound_uploads(loop, tickets)
    pending_uploads = deepcopy(loop._current_uploads)
    assert pending_uploads.get('request_id') is None
    loop._reset_turn_tracking()
    user = user or '新附件对应的旧对象尚未明确，请先选择分别替换哪个旧对象，再继续原请求。'
    loop.messages.append({'role': 'user', 'content': user, 'request_id': 'msg_object_choice'})
    loop._prepare_analysis_turn(user)
    expected_uploads = {**pending_uploads, 'request_id': 'msg_object_choice'}
    assert loop._current_uploads == expected_uploads
    if permitted is not None:
        from data_agent.llm.client import ToolCall
        from tests.support.execution_authorization import authorize_existing_request
        author = authorize_existing_request(loop, permitted=permitted, proposed=[
            ToolCall('fixture_reload', 'reload_data', {'source':tickets[0].filename, 'name':'other'})])
        assert author.requests[0]['current_uploads'] == expected_uploads
    kernel_request_frame(loop, ['ask_user_question', 'reload_data', 'replace_current_analysis_source'])
    _publication_owner.publication_prompt(loop)
    frame = kernel_request_frame(loop, ['ask_user_question', 'reload_data', 'replace_current_analysis_source'])
    view = json.loads(frame.view_json)
    assert view['current_uploads'] == {k: v for k, v in expected_uploads.items() if k != 'request_id'}
    assert loop._current_uploads == expected_uploads
    assert {u['upload_id'] for u in view['current_uploads']['uploads']} == {t.upload_id for t in tickets}
    proposal = {'source_ref': view['request_source']['message_ref'], 'relations': [
        {'upload_id': t.upload_id, 'relation': 'replace', 'candidates': ['m06_promo', 'other']} for t in tickets]}
    candidate = build_upload_object_binding_candidate(loop, frame, proposal, turn_id='actual_object_call') if build_card else None
    return loop, cfg, frame, candidate, tickets


def select_binding(loop, candidate, targets):
    """A genuine original card transition and selected response, without a data action."""
    service = confirmation_runtime.confirmation_service(loop)
    created = service.request(candidate)
    assert created.record is not None and created.record.confirmation_id == candidate.confirmation_id
    card = service.checkpoint(loop.session_id)
    assert card.confirmation_id == candidate.confirmation_id
    value, = [o.value for o in card.options if [r['dataset'] for r in json.loads(o.value)] == targets]
    return service.respond(loop.session_id, card.confirmation_id, value, card.version, 'real-object-choice')


def test_object_selection_records_only_and_selected_other_preserves_original_m06_answer(engine, tmp_path):
    from data_agent.agent.publication.answer_source import answer_baselines
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.uploads import validate_upload_object_binding_candidate
    loop, _, _, candidate, tickets = binding_case(engine, tmp_path)
    state = loop.context.analysis_state
    original_ref = deepcopy(state.accepted_answers[0])
    original_answer = read_answer(loop.session_id, original_ref)
    before = {name: deepcopy(loop.context.workspace._publication_data_identity(name)) for name in ['m06_promo', 'other']}
    receipts = deepcopy(state.tool_receipts)
    requirements = deepcopy(state.answer_requirements)
    record = select_binding(loop, candidate, ['other'])
    assert record.resolution_action == 'record_confirmation_answer'
    assert state.tool_receipts == receipts and state.answer_requirements == requirements
    assert {name: loop.context.workspace._publication_data_identity(name) for name in before} == before
    assert validate_upload_object_binding_candidate(loop.context, record)
    receipt_id, result = native_tool_receipt(loop, 'automatic', 'reload_data', {'source': tickets[0].filename, 'name': 'other'})
    assert receipt_id and result['status'] == 'loaded'
    assert loop.context.workspace._publication_data_identity('m06_promo') == before['m06_promo']
    assert loop.context.workspace._publication_data_identity('other') != before['other']
    assert read_answer(loop.session_id, original_ref) == original_answer
    assert any(a['answer_id'] == original_ref['answer_id'] for a in answer_baselines(loop))
    assert validate_upload_object_binding_candidate(loop.context, record)


@pytest.mark.parametrize('fault', ['ticket_bytes', 'target_version', 'free_text'])
def test_object_card_rejects_real_changed_originals_and_nonoption_answers(engine, tmp_path, fault):
    from data_agent.session.uploads import validate_upload_object_binding_candidate, guard_upload_object_replacement
    from data_agent.agent.publication.contracts import ContractError, digest
    loop, _, frame, candidate, tickets = binding_case(engine, tmp_path)
    service = confirmation_runtime.confirmation_service(loop)
    service.request(candidate)
    card = service.checkpoint(loop.session_id)
    if fault == 'ticket_bytes':
        tickets[0].path.write_bytes(tickets[0].path.read_bytes() + b'\n')
        assert not validate_upload_object_binding_candidate(loop.context, card)
    elif fault == 'target_version':
        from tests.support.source_units import external_source_write
        external_source_write(loop, 'other', pd.DataFrame({'amount': [999]}))
        assert not validate_upload_object_binding_candidate(loop.context, card)
    else:
        from data_agent.agent.confirmation.models import ConfirmationAnswerError
        before_identities = deepcopy(loop.context.workspace._publication_source_identities())
        before_receipts = deepcopy(loop.context.analysis_state.tool_receipts)
        events_path = service._store(loop.session_id).events_path
        before_events = events_path.read_bytes()
        with pytest.raises(ConfirmationAnswerError):
            service.respond(loop.session_id, card.confirmation_id, '模型认为选other即可', card.version, 'free-text-is-not-choice')
        unchanged = service.get(loop.session_id, card.confirmation_id)
        assert unchanged.status.value == 'suspended' and unchanged.version == card.version
        assert unchanged.response is None and events_path.read_bytes() == before_events
        assert loop.context.workspace._publication_source_identities() == before_identities
        assert loop.context.analysis_state.tool_receipts == before_receipts
    payload = tickets[0].path.read_bytes()
    physical = {'path': str(tickets[0].path.resolve()), 'source_id': digest(str(tickets[0].path.resolve())),
                'sha256': digest(payload.decode('utf-8')), 'size': len(payload)}
    with pytest.raises(ContractError):
        guard_upload_object_replacement(loop.context, tool_name='reload_data',
            arguments={'source': tickets[0].filename, 'name': 'other'}, input_file=physical, frame=frame)
    if fault == 'free_text':
        value, = [o.value for o in card.options if [r['dataset'] for r in json.loads(o.value)] == ['other']]
        resolved = service.respond(loop.session_id, card.confirmation_id, value, card.version, 'then-real-option')
        assert resolved.status.value == 'resolved' and resolved.response == value
        assert loop.context.workspace._publication_source_identities() == before_identities
        assert loop.context.analysis_state.tool_receipts == before_receipts
        receipt, result = native_tool_receipt(loop, 'automatic', 'reload_data', {'source': tickets[0].filename, 'name': 'other'})
        assert receipt and result['status'] == 'loaded', result


def test_multiple_selected_mappings_allow_only_their_own_actual_reload_effects(engine, tmp_path, monkeypatch):
    from data_agent.session.uploads import validate_upload_object_binding_candidate
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg, frame, candidate, tickets = binding_case(engine, tmp_path, upload_count=2, filename='same-replacement.csv', permitted=None)
    assert len(tickets) == 2 and tickets[0].filename == tickets[1].filename == 'same-replacement.csv'
    assert tickets[0].upload_id != tickets[1].upload_id and tickets[0].sha256 != tickets[1].sha256
    offered = json.loads(frame.view_json)['current_uploads']['uploads']
    aliases = {u['upload_id']: u['dataset'] for u in offered}
    assert len(set(aliases.values())) == 2
    # Claimed tickets are not loaded datasets. Same-filename choices identify
    # the exact two original tickets before either provisional alias is loaded.
    assert all(all(ticket.upload_id in option.label for ticket in tickets) for option in candidate.options)
    assert all(tickets[0].filename in option.label for option in candidate.options)
    assert len(candidate.options) == 2
    assert all(len({r['dataset'] for r in json.loads(o.value)}) == 2 for o in candidate.options)
    record = select_binding(loop, candidate, ['m06_promo', 'other'])
    state = loop.context.analysis_state
    owner = next(r for r in state.answer_requirements if r['id'] == state.active_business_requirement_id)
    owner_id = owner['id']
    original_ref = deepcopy(state.accepted_answers[0])
    original_answer = read_answer(loop.session_id, original_ref)
    original_bytes = (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes()
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    mappings = list(zip(tickets, ['m06_promo', 'other']))
    actions = []
    for index, (ticket, name) in enumerate(mappings):
        actions.extend([
            ToolCall(f'reload_{index}', 'reload_data', {'source':'upload:' + ticket.upload_id, 'name':name}),
            ToolCall(f'replace_{index}', 'replace_current_analysis_source', {'data':name, 'replacement':name}),
        ])
    authorize_existing_request(loop, permitted=('reload_data', 'replace_current_analysis_source'), proposed=actions)
    for index, (ticket, name) in enumerate(mappings):
        source = 'upload:' + ticket.upload_id
        receipt, result = native_tool_receipt(loop, 'automatic', 'reload_data', {'source': source, 'name': name})
        assert receipt and result['status'] == 'loaded', result
        actual = next(r for r in state.tool_receipts if r['id'] == receipt)
        assert actual['arguments']['source'] == source
        assert actual['operation_binding']['input_file']['sha256'] == ticket.sha256
        assert actual['operation_binding']['upload_object_binding']['upload_id'] == ticket.upload_id
        assert actual['operation_binding']['upload_object_binding']['confirmation_id'] == record.confirmation_id
        assert loop.context.workspace.get(name)['amount'].tolist() == [100 * (index + 1)]
        assert validate_upload_object_binding_candidate(loop.context, record)
        changed, result = native_tool_receipt(loop, 'automatic', 'replace_current_analysis_source', {'data': name, 'replacement': name})
        assert changed and result['status'] == 'source_replaced'
        assert state.active_business_requirement_id == owner_id
        assert validate_upload_object_binding_candidate(loop.context, record)
    assert len([r for r in state.tool_receipts if r['tool_name'] == 'reload_data']) == 2
    from data_agent.agent.request_context import current_request_root, _source
    from data_agent.session.history import load_canonical_history
    from data_agent.agent import execution_authorization as authorization_owner
    from data_agent.agent.execution_authorization import verify_recorded_source_change
    from data_agent.agent.publication.contracts import ContractError
    history = load_canonical_history(loop.session_id)
    current = current_request_root(state, history.messages)
    original = _source(history, current['source_message_ref'])
    completed = tuple(r for r in state.tool_receipts if r.get('request_requirement_id') == current['id']
                      and r['tool_name'] in {'reload_data', 'replace_current_analysis_source'})
    assert len(completed) == 4 and verify_recorded_source_change(loop.context, current, original, completed)
    checked = authorization_owner.read_authorization_record(loop.session_id, current, current['execution_authorization']['binding'])
    # A module alias returning a formerly valid decision cannot replace the
    # captured original reader or excuse changed physical C14 bytes.
    reference = current['execution_authorization']['response_ref']
    original_sha = reference['sha256']
    try:
        reference['sha256'] = 'sha256:' + '0' * 64
        with monkeypatch.context() as changed_reader:
            changed_reader.setattr(authorization_owner, 'read_authorization_record', lambda *args, **kwargs: checked)
            with pytest.raises(ContractError) as rejected:
                verify_recorded_source_change(loop.context, current, original, completed)
            assert rejected.value.code == 'execution_authorization_original'
    finally:
        reference['sha256'] = original_sha
    assert verify_recorded_source_change(loop.context, current, original, completed)
    assert read_answer(loop.session_id, original_ref) == original_answer
    assert (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes() == original_bytes
    assert len(confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records) == 1


@pytest.mark.parametrize('boundary', ['pending', 'new_request', 'permission_root', 'denied_action'])
def test_object_choice_does_not_authorize_unanswered_stale_or_denied_consumption(engine, tmp_path, monkeypatch, boundary):
    from data_agent.session.uploads import guard_upload_object_replacement, validate_upload_object_binding_candidate
    from data_agent.agent.publication.contracts import ContractError, digest
    from data_agent.agent.publication.turns import bind_turn_owner
    permitted = ('tool_search', 'ask_user_question', 'replace_current_analysis_source') if boundary == 'denied_action' else ('ask_user_question', 'reload_data', 'replace_current_analysis_source')
    loop, cfg, frame, candidate, tickets = binding_case(engine, tmp_path, permitted=permitted)
    if boundary == 'pending':
        confirmation_runtime.confirmation_service(loop).request(candidate)
        confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    else:
        record = select_binding(loop, candidate, ['other'])
    before = deepcopy(loop.context.workspace._publication_source_identities())
    original_workspace_dir = cfg.workspace_dir
    original_permission_root = cfg.project_resolved.resolve()
    original_answer_path = cfg.sessions_resolved / loop.session_id / loop.context.analysis_state.accepted_answers[0]['path']
    original_files = {original_answer_path: original_answer_path.read_bytes(), tickets[0].path: tickets[0].path.read_bytes()}
    if boundary == 'new_request':
        previous_uploads = deepcopy(loop._current_uploads)
        loop._reset_turn_tracking()
        user = '继续原讨论，不能借历史对象卡选择新目标。'
        loop.messages.append({'role': 'user', 'content': user, 'request_id': 'msg_different_object_request'})
        loop._prepare_analysis_turn(user)
        from data_agent.llm.client import ToolCall
        from tests.support.execution_authorization import authorize_existing_request
        author = authorize_existing_request(loop, permitted=('reload_data',), proposed=[ToolCall(
            'new_request_reload', 'reload_data', {'source': 'upload:' + tickets[0].upload_id, 'name': 'other'})])
        assert author.requests[0]['current_uploads'] == {}
        assert loop._current_uploads == previous_uploads
        kernel_request_frame(loop, ['reload_data'])
        _publication_owner.publication_prompt(loop)
        frame = kernel_request_frame(loop, ['reload_data'])
        assert json.loads(frame.view_json)['current_uploads'] == {}
        assert loop._current_uploads == previous_uploads
        assert not validate_upload_object_binding_candidate(loop.context, record)
    elif boundary == 'permission_root':
        assert record.resolution_params['upload_object_binding']['permission']['project_root'] == str(original_permission_root)
        monkeypatch.setattr(cfg, 'workspace_dir', tmp_path / 'different-workspace-permission')
        assert cfg.project_resolved.resolve() != original_permission_root
        assert not validate_upload_object_binding_candidate(loop.context, record)
    payload = tickets[0].path.read_bytes()
    import hashlib
    physical = {'path': str(tickets[0].path.resolve()), 'source_id': digest(str(tickets[0].path.resolve())),
                'sha256': 'sha256:' + hashlib.sha256(payload).hexdigest(), 'size': len(payload)}
    if boundary in {'new_request', 'denied_action'}:
        # The object resolver can return an association without granting the
        # requested action. Exercise the owner that can admit a real write.
        receipts_before = deepcopy(loop.context.analysis_state.tool_receipts)
        receipt, result = native_tool_receipt(loop, 'registry', 'reload_data',
            {'source': 'upload:' + tickets[0].upload_id, 'name': 'other'})
        assert not receipt and 'error' in result, result
        assert loop.context.analysis_state.tool_receipts == receipts_before
    else:
        with pytest.raises(ContractError):
            with bind_turn_owner(loop, frame):
                guard_upload_object_replacement(loop.context, tool_name='reload_data',
                    arguments={'source': tickets[0].filename, 'name': 'other'}, input_file=physical)
    if boundary == 'permission_root':
        monkeypatch.setattr(cfg, 'workspace_dir', original_workspace_dir)
        assert cfg.project_resolved.resolve() == original_permission_root
    assert loop.context.workspace._publication_source_identities() == before
    assert all(path.read_bytes() == raw for path, raw in original_files.items())


def test_cold_object_selection_reloads_original_ledger_without_mutating_evidence(engine, tmp_path):
    from contextvars import Context
    from data_agent.agent.context import use_agent_context, get_current_context
    from data_agent.agent.publication.turns import bind_turn_owner
    from data_agent.agent.publication.contracts import digest
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.uploads import guard_upload_object_replacement, validate_upload_object_binding_candidate
    import hashlib
    loop, cfg, _, candidate, tickets = binding_case(engine, tmp_path)
    record = select_binding(loop, candidate, ['other'])
    parent = get_current_context()
    def cold_read():
        manager = AgentManager(client_factory=lambda **kw: object(), auxiliary_client_factory=lambda: object())
        cold = manager.get_or_create(session_id=loop.session_id)
        assert cold is not loop
        with use_agent_context(cold.context):
            original = confirmation_runtime.confirmation_service(cold).get(loop.session_id, record.confirmation_id)
            paths = [cfg.sessions_resolved / loop.session_id / 'confirmations' / name for name in ['events.jsonl', 'snapshot.json']]
            before = [p.read_bytes() for p in paths]
            assert validate_upload_object_binding_candidate(cold.context, original)
            cold._reset_turn_tracking()
            kernel_request_frame(cold, ['reload_data'])
            _publication_owner.publication_prompt(cold)
            frame = kernel_request_frame(cold, ['reload_data'])
            raw = tickets[0].path.read_bytes()
            with bind_turn_owner(cold, frame):
                proof = guard_upload_object_replacement(cold.context, tool_name='reload_data',
                    arguments={'source': tickets[0].filename, 'name': 'other'}, input_file={
                        'path': str(tickets[0].path.resolve()), 'source_id': digest(str(tickets[0].path.resolve())),
                        'sha256': 'sha256:' + hashlib.sha256(raw).hexdigest(), 'size': len(raw)})
            assert proof['confirmation_id'] == record.confirmation_id and proof['response_id'] == record.response_id
            assert [p.read_bytes() for p in paths] == before
    Context().run(cold_read)
    assert get_current_context() is parent


@pytest.mark.parametrize('ticket_changed', [False, True], ids=['valid', 'changed-ticket'])
def test_cold_historical_upload_card_replays_exact_ticket_without_writes(engine, tmp_path, ticket_changed):
    from contextvars import Context
    from tests.support.publication_inputs import load_original_input
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from tests.test_n2_multiturn_context import B, ReturnAuthor, fixed_client
    from tests.test_publication_runtime_semantics import _UploadObjectsOnlyModel

    loop, cfg = engine
    for name, amount in [('old_left', 10), ('old_right', 20)]:
        path = tmp_path / f'{name}.csv'
        path.write_text(f'amount\n{amount}\n', encoding='utf-8')
        receipt, loaded = load_original_input(loop, path, name)
        assert receipt and loaded['status'] == 'loaded', loaded
    model = _UploadObjectsOnlyModel('', None, None, None, [], [],
        terminal_content=[{'purpose': 'limitation', 'text': '已记录原对象选择。'}],
        authorization_permissions=('tool_search', 'ask_user_question', 'reload_data'))
    app = create_app()
    manager = AgentManager(client_factory=lambda **kw: pytest.fail('a session read created a loop'))
    manager._loops[loop.session_id] = loop
    app.config['agent_manager'] = manager
    http = app.test_client()
    sid = loop.session_id
    requests = []
    loop.client = loop.auxiliary_llm_client = fixed_client(model, requests)
    def ask(question, uploads=()):
        response = Context().run(http.post, '/api/chat', json={'session_id': sid,
            'message': question, 'uploads': uploads})
        assert response.status_code == 200
        return response.get_data(as_text=True)
    def session():
        response = Context().run(http.get, '/api/sessions/' + sid)
        assert response.status_code == 200
        return response.get_json()

    upload = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n100\n'), 'new-source.csv')},
                       content_type='multipart/form-data').get_json()
    original = '先确认新附件应替换哪个旧对象，再继续替换。'
    assert '"status": "suspended"' in ask(original, [upload])
    opened = session()['active_confirmation']
    assert opened and opened['confirmation_id'].startswith('upload_object_')
    loop.client = loop.auxiliary_llm_client = fixed_client(ReturnAuthor(B, [], 'none',
        [{'purpose': 'knowledge', 'text': '右偏分布的尾部向较大取值延伸。'}]), requests)
    assert '"status": "completed"' in ask(B)
    hot = session()
    assert hot['active_confirmation'] is None
    old, = hot['historical_confirmations']
    original_message, = [m for m in hot['messages'] if m.get('request_id') == old['request_id']]
    assert original_message['content'] == original
    assert all(old[k] == opened[k] for k in ('confirmation_id', 'version', 'options'))

    store = confirmation_runtime.confirmation_service(loop)._store(sid)
    events = store.events_path.read_bytes()
    snapshot = store.snapshot_path.read_bytes()
    own = cfg.sessions_resolved / sid
    if ticket_changed:
        (own / 'uploads' / upload['upload_id'] / 'new-source.csv').write_bytes(b'amount\n999\n')
    manager.remove(sid)
    count = len(requests)
    cold = session()
    assert cold['historical_confirmations'] == ([] if ticket_changed else [old])
    assert cold['active_confirmation'] is None and manager.get(sid) is None
    assert len(requests) == count
    assert store.events_path.read_bytes() == events and store.snapshot_path.read_bytes() == snapshot


@pytest.mark.parametrize('explicit,preloaded', [(False, False), (True, False), (False, True)])
def test_actual_new_alias_load_cannot_choose_an_old_target_but_explicit_relation_needs_no_reload_permission(engine, tmp_path, explicit, preloaded):
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    # Grant the input alias explicitly while leaving the old-object question
    # unresolved. Loading alone must never decide that separate relation.
    user = ('请将本轮附件载入 m06_promo_v2，并将 m06_promo 业务改用这个新对象。' if explicit else
            '请将本轮附件加载为 fresh_alias；新附件对应的旧对象尚未明确，请先选择分别替换哪个旧对象，再继续原请求。')
    loop, _, frame, _, tickets = binding_case(engine, tmp_path, user=user, build_card=False, permitted=None)
    before = deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
    owner_id = loop.context.analysis_state.active_business_requirement_id
    replacement = (json.loads(frame.view_json)['current_uploads']['uploads'][0]['dataset'] if preloaded
                   else 'm06_promo_v2' if explicit else 'fresh_alias')
    proposed = ([] if preloaded else [ToolCall('new_input', 'load_data',
        {'source': 'upload:' + tickets[0].upload_id, 'name': replacement})])
    proposed.append(ToolCall('new_relation', 'replace_current_analysis_source',
        {'data': 'm06_promo', 'replacement': replacement}))
    authorize_existing_request(loop,
        permitted=('tool_search', 'ask_user_question', 'load_data', 'replace_current_analysis_source'),
        proposed=proposed)
    if not preloaded:
        receipt, result = native_tool_receipt(loop, 'automatic', 'load_data', {'source': 'upload:' + tickets[0].upload_id, 'name': replacement})
        assert receipt and result['status'] == 'loaded'
    assert loop.context.workspace._publication_data_identity('m06_promo') == before
    changed, result = native_tool_receipt(loop, 'automatic', 'replace_current_analysis_source',
        {'data': 'm06_promo', 'replacement': replacement})
    owner = next(r for r in loop.context.analysis_state.answer_requirements if r['id'] == owner_id)
    if explicit:
        assert changed and result['status'] == 'source_replaced', result
        assert owner['source_data_identities'][replacement] == loop.context.workspace._publication_data_identity(replacement)
    else:
        assert not changed and result['code'] in {'upload_object_selection','execution_not_authorized'}, result
        assert owner['source_data_identities']['m06_promo'] == before
    assert loop.context.workspace._publication_data_identity('m06_promo') == before
    assert not any(r['tool_name'] == 'reload_data' for r in loop.context.analysis_state.tool_receipts)
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records



def test_real_filename_containing_old_alias_does_not_identify_replacement_target(engine, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    filename = 'm06_promo-v2.csv'
    user = ('请将 ' + filename + ' 作为同一业务对象新版载入并更新其业务来源。'
            '请先将本轮附件加载为 fresh_alias，旧对象尚未选择。')
    loop, cfg, frame, _, tickets = binding_case(engine, tmp_path, filename=filename, user=user, build_card=False, permitted=None)
    authorize_existing_request(loop,
        permitted=('tool_search', 'ask_user_question', 'load_data', 'reload_data', 'replace_current_analysis_source'),
        proposed=[ToolCall('new_input', 'load_data', {'source': 'upload:' + tickets[0].upload_id, 'name': 'fresh_alias'}),
                  ToolCall('ambiguous_reload', 'reload_data', {'source': tickets[0].filename, 'name': 'm06_promo'}),
                  ToolCall('ambiguous_relation', 'replace_current_analysis_source',
                           {'data': 'm06_promo', 'replacement': 'fresh_alias'})])
    assert filename in user and user.replace(filename, '').count('m06_promo') == 0
    assert json.loads(frame.view_json)['current_uploads']['uploads'][0]['filename'] == filename
    state = loop.context.analysis_state
    originals = {name: deepcopy(loop.context.workspace._publication_data_identity(name)) for name in ['m06_promo', 'other']}
    old_answer_ref = deepcopy(state.accepted_answers[0])
    old_answer = read_answer(loop.session_id, old_answer_ref)
    old_answer_path=cfg.sessions_resolved/loop.session_id/old_answer_ref['path']
    old_answer_bytes=old_answer_path.read_bytes()
    owner_id = state.active_business_requirement_id
    from data_agent.agent.publication.contracts import ContractError, digest
    from data_agent.session.uploads import guard_upload_object_replacement
    payload=tickets[0].path.read_bytes()
    with pytest.raises(ContractError) as rejected:
        guard_upload_object_replacement(loop.context,tool_name='reload_data',
            arguments={'source':tickets[0].filename,'name':'m06_promo'},frame=frame,
            input_file={'path':str(tickets[0].path.resolve()),
                        'source_id':digest(str(tickets[0].path.resolve())),
                        'sha256':digest(payload.decode('utf-8')),'size':len(payload)})
    assert rejected.value.code=='upload_object_selection'
    reloaded, result = native_tool_receipt(loop, 'automatic', 'reload_data',
        {'source': tickets[0].filename, 'name': 'm06_promo'})
    assert not reloaded and result['code'] in {'upload_object_selection','execution_not_authorized'}, result
    assert {name: loop.context.workspace._publication_data_identity(name) for name in originals} == originals
    loaded, result = native_tool_receipt(loop, 'automatic', 'load_data',
        {'source': 'upload:' + tickets[0].upload_id, 'name': 'fresh_alias'})
    assert loaded and result['status'] == 'loaded', result
    changed, result = native_tool_receipt(loop, 'automatic', 'replace_current_analysis_source',
        {'data': 'm06_promo', 'replacement': 'fresh_alias'})
    assert not changed and result['code'] in {'upload_object_selection','execution_not_authorized'}, result
    owner = next(r for r in state.answer_requirements if r['id'] == owner_id)
    assert owner['source_data_identities']['m06_promo'] == originals['m06_promo']
    assert {name: loop.context.workspace._publication_data_identity(name) for name in originals} == originals
    assert read_answer(loop.session_id, old_answer_ref) == old_answer
    assert old_answer_path.read_bytes()==old_answer_bytes
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records


@pytest.mark.parametrize('original',[
    '新附件对应的旧对象尚未明确，请先选择分别替换哪个旧对象，再继续原请求。',
    '本轮附件请先加载为新别名，再用它更新原业务；尚未选择对应的旧对象。'])
def test_c14_permitted_technical_input_does_not_choose_the_old_business_object(engine,tmp_path,original):
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    loop,cfg,_,_,tickets=binding_case(engine,tmp_path,user=original,build_card=False, permitted=None)
    state=loop.context.analysis_state
    owner_id=state.active_business_requirement_id
    owner=deepcopy(next(r for r in state.answer_requirements if r['id']==owner_id))
    identities=deepcopy(loop.context.workspace._publication_source_identities())
    receipts=deepcopy(state.tool_receipts)
    originals={cfg.sessions_resolved/loop.session_id/ref['path']:
        (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes() for ref in state.accepted_answers}
    load={'source':'upload:'+tickets[0].upload_id,'name':'arbitrary_alias'}
    relation={'data':'m06_promo','replacement':'arbitrary_alias'}
    author=authorize_existing_request(loop,permitted=('load_data','replace_current_analysis_source'),
        proposed=[ToolCall('unnamed_input','load_data',load),
                  ToolCall('unselected_object','replace_current_analysis_source',relation)])
    assert len(author.requests)==1 and author.requests[0]['current_request']['text']==original
    from tests.support.publication_inputs import read_original_frame
    receipt,loaded=native_tool_receipt(loop,'automatic','load_data',load)
    assert receipt and loaded['status']=='loaded'
    assert read_original_frame(loop,'arbitrary_alias')['amount'].tolist()==[100]
    assert loop.context.workspace._publication_data_identity('arbitrary_alias')==loaded['data_identity']
    replacement,result=native_tool_receipt(loop,'automatic','replace_current_analysis_source',relation)
    assert not replacement and result['code']=='upload_object_selection',result
    assert len(author.requests)==1
    assert all(loop.context.workspace._publication_data_identity(n)==identity for n,identity in identities.items())
    assert all(next(r for r in state.tool_receipts if r['id']==old['id'])==old for old in receipts)
    assert len(state.tool_receipts)==len(receipts)+1
    assert next(r for r in state.answer_requirements if r['id']==owner_id)==owner
    assert all(path.read_bytes()==raw for path,raw in originals.items())
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records


def _single_business_upload(loop, amount, filename, *, dated=False):
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session, stage_bound_uploads
    raw = (f'date,amount\n2026-01-01,{amount // 2}\n2026-01-02,{amount - amount // 2}\n' if dated
           else f'amount\n{amount}\n').encode()
    with create_app().test_client() as http:
        response = http.post('/api/upload', data={'file': (io.BytesIO(raw), filename)}, content_type='multipart/form-data')
        assert response.status_code == 200
        reference = response.get_json()
    ticket, = bind_uploads_to_session(loop.session_id, [reference])
    stage_bound_uploads(loop, [ticket])
    return ticket


def _single_business_publish(loop, ticket, amount, *, initial=False, user=None, complete=True, pending_history=False,
                             alias='m06_promo', previous_alias='m06_promo', original_inputs=()):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response, ToolCall
    input_tool = 'load_data' if initial or previous_alias != alias else 'reload_data'
    actions = [(input_tool, {'source': 'upload:' + ticket.upload_id, 'name': alias})]
    if initial:
        actions.append(('start_analysis', {'datasets': [alias]}))
    else:
        actions.insert(0,('continue_analysis',{}))
        actions.append(('replace_current_analysis_source', {'data': previous_alias, 'replacement': alias}))
    # The shared prerequisite question asks for the amount total only. An
    # explicit row count is covered by its separate original witness; this
    # author proposes only the independently required amount total.
    actions.append(('describe_dataset', {'name': alias, 'record_count': False, 'sum_columns': ['amount']}))
    permitted = ('tool_search', *(name for name, _ in actions))
    class Author(_NativeProductModel):
        def chat(self, messages, system='', tools=None, **kwargs):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content'])
                from data_agent.tools.registry import EXECUTION_DOMAINS
                domains=sorted({EXECUTION_DOMAINS[name] for name in permitted if name in EXECUTION_DOMAINS})
                selected={row['business_id'] for row in request.get('prior_business',())
                    if previous_alias in row.get('effective_source_identities',row.get('source_identities',{}))} if not initial else set()
                if not initial:assert len(selected)==1
                self.authorization_scope={'decision':'allow',
        'businesses':sorted(selected),
        'sources':[{'source_ref':_source_name,'operations':domains,'fields':None,'row_scope':None,'allow_derived':True} for _source_name in [n for n in dict.fromkeys([*[name for name in (previous_alias,alias) if not initial and name in request['source_identities']],
            *[row['dataset'] for row in request.get('current_uploads',{}).get('uploads',[]) if row['upload_id']==ticket.upload_id]])]],
        'operations':domains,
        'parameter_limits':[],
        'files':[{'path':'upload:'+ticket.upload_id,'sha256':'sha256:'+ticket.sha256.removeprefix('sha256:')}],
        'method_limits':[{'operation':domain,'methods':[name for name in permitted if EXECUTION_DOMAINS.get(name)==domain]} for domain in domains],
        'answer_refs':[],
        'output_limits':[]}
            if '</accepted_answer_contract>\n' in system and self.actions and not self.authorization_requests:
                offered = {(tool.get('function', tool))['name'] for tool in tools}
                missing={name for name,_ in self.actions}-offered
                if missing:
                    self.calls.append('tool_search')
                    return Response(tool_calls=[ToolCall('discover_business_actions','tool_search',{'keyword':' '.join(sorted(missing))})])
                batch, self.actions = self.actions, []
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                if not initial:
                    business,=[task for task in view['business_tasks']['tasks']
                        if set(task['source_data_identities'])=={previous_alias}]
                    batch=[(name,{'task_id':business['id']} if name=='continue_analysis' else args)
                           for name,args in batch]
                offered = {(tool.get('function', tool))['name'] for tool in tools}
                assert {name for name, _ in batch} <= offered
                return Response(tool_calls=[ToolCall('business_' + str(i), name, args)
                                            for i, (name, args) in enumerate(batch)])
            return super().chat(messages, system=system, tools=tools, **kwargs)

    model = Author('', None, None, None, [], actions, expected_root_kind='result',
        expected_result_available=None if complete else False,
        terminal_content=[], product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}],
        authorization_permissions=permitted)
    prior_author=loop.auxiliary_llm_client
    for declared in [*original_inputs,*getattr(prior_author,'review_originals',
            getattr(prior_author,'fixture_review_originals',())),
            '请将本轮附件加载为 m06_promo，并报告 amount 原合计。',
            '本轮附件是同一业务数据的新版，请继续报告原合计。']:
        declare_review_original(model,original=declared)
    loop.client = loop.auxiliary_llm_client = model
    user = user or ('请将本轮附件加载为 m06_promo，并报告 amount 原合计。' if initial else
                    '本轮附件是同一业务数据的新版，请继续报告原合计。')
    prior_answers = {r['answer_id'] for r in loop.context.analysis_state.accepted_answers}
    declare_review_original(loop,original=user)
    result = loop.run_turn_structured(user)
    assert result.content and not result.execution_notice
    current_message = next(m for m in reversed(loop.messages) if m.get('role') == 'user' and m.get('request_id'))
    roots = [r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')
             and r.get('source_message_ref') == current_message['request_id'] and r.get('original_text') == user]
    assert len(roots) == 1
    fresh = [r for r in loop.context.analysis_state.accepted_answers if r['answer_id'] not in prior_answers]
    assert len(fresh) == 1, 'This turn did not commit a new AcceptedAnswer; a prior sum cannot complete it.'
    reference, = fresh
    answer = read_answer(loop.session_id, reference)
    assert answer['turn_id'] == loop._publication_turn_id and answer['body'] == result.content
    current = [r for r in answer['source_snapshot']['requirements'] if r.get('request_root')
               and r['id'] == roots[0]['id'] and r['source_turn'] == current_message['request_id']]
    assert len(current) == 1 and current[0]['text'] == user
    outcome, = [r for r in answer['requirement_outcomes'] if r['requirement_id'] == roots[0]['id']]
    assert outcome['status'] == ('answered' if complete else 'partial')
    assert not any(issue['code'] == 'business_effect_missing'
                   and (not pending_history or roots[0]['id'] in issue['requirement_ids'])
                   for issue in answer['issues'])
    published = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim'
                 and t['disposition'] == 'accepted' and roots[0]['id'] in t['requirement_ids']}
    sums = [c for c in answer['source_snapshot']['claims'] if c['id'] in published
            and c['target'].get('tool') == 'describe_dataset' and c['target'].get('statistic') == 'sum']
    assert sums and all(c['value'] == amount for c in sums)
    actual = next(r for r in reversed(loop.context.analysis_state.tool_receipts)
                  if r['tool_name'] == 'describe_dataset' and r['arguments'].get('name') == alias
                  and r.get('request_requirement_id') == roots[0]['id'])
    assert any(b['receipt_id'] == actual['id'] for c in sums for b in c['basis_refs'])
    # Every original has one independent C14 business decision, including a
    # new upload. No registration or local literal-sum licence supplies it.
    assert len(model.authorization_requests) == 1
    if model.authorization_requests and 'proposed_actions' in model.authorization_requests[0]:
        # Locally checked input/measurement actions do not consume C14; the
        # proposal can only carry the actions that genuinely need the vote.
        assert {row['name'] for row in model.authorization_requests[0]['proposed_actions'].values()} <= {
            name for name, _ in actions}
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records
    return reference, answer


def test_repeated_historical_ticket_delivers_from_the_latest_reload_occurrence(engine, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.source_archives import verified_route_archive

    loop, cfg = engine
    first = _single_business_upload(loop, 180, 'dated-original.csv', dated=True)
    refs = [_single_business_publish(loop, first, 180, initial=True)]
    second = _single_business_upload(loop, 100, 'undated-second.csv')
    refs.append(_single_business_publish(loop, second, 100))
    for ticket, value in ((first, 180), (second, 100)):
        question = f'回到原订单业务，把 {ticket.filename} 恢复到 m06_promo，再报告 amount 原合计。'
        refs.append(_single_business_publish(loop, ticket, value, user=question))
    state = loop.context.analysis_state
    owner, = [r for r in state.answer_requirements if r.get('business_changes')]
    first_change, back, last = owner['business_changes']
    assert first_change['new_identity'] == last['new_identity'] == back['old_identity']
    assert first_change['old_identity'] == last['old_identity'] == back['new_identity']
    old, new = last['old_identity'], last['new_identity']
    receipts = {r['id']: r for r in state.tool_receipts}
    folder = cfg.sessions_resolved / loop.session_id
    path = folder / receipts[last['reload_receipt_id']]['detail_ref']['path']
    raw = path.read_bytes()
    latest_archive = json.loads(raw)['archived_dataset']
    assert latest_archive != json.loads((folder / receipts[first_change['reload_receipt_id']]['detail_ref']['path'])
                                        .read_bytes())['archived_dataset']
    assert verified_route_archive(loop.context, 'm06_promo', old, new) == latest_archive
    root, = [r for r in state.answer_requirements if r.get('request_root')
             and r.get('source_message_ref') == last['source_message_ref']]
    authorization = root['execution_authorization']
    try:
        for version in ('v1', 'v2'):
            root['execution_authorization'] = dict(authorization,
                schema='request_execution_authorization.' + version,
                allowed_contracts={'reload_data': 'sha256:by-name', 'replace_current_analysis_source': 'sha256:by-name'})
            assert verified_route_archive(loop.context, 'm06_promo', old, new) is None
            assert [read_answer(loop.session_id, ref) for ref, _ in refs] == [answer for _, answer in refs]
    finally:
        root['execution_authorization'] = authorization
    # Damage or remove just the newest business proof. An older reload into the
    # same exact identity must never be chosen as the current occurrence.
    try:
        path.write_bytes(raw + b' ')
        assert verified_route_archive(loop.context, 'm06_promo', old, new) is None
    finally:
        path.write_bytes(raw)
    owner['business_changes'].pop()
    try:
        assert verified_route_archive(loop.context, 'm06_promo', old, new) is None
    finally:
        owner['business_changes'].append(last)
    assert [read_answer(loop.session_id, ref) for ref, _ in refs] == [answer for _, answer in refs]
    (tmp_path / 'repeated-reload-answers.json').write_text(
        json.dumps(refs, ensure_ascii=False), encoding='utf-8')


def test_same_name_reload_delivers_sum_when_older_routes_have_no_current_equivalent(engine):
    from pathlib import Path

    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs, trust_delivery_gap
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.source_archives import verified_route_archive
    from data_agent.session.workspace_metadata import decode_workspace_metadata, encode_workspace_metadata
    from tests.test_n2_multiturn_context import ReturnAuthor, fixed_client

    loop, cfg = engine
    state = loop.context.analysis_state
    folder = cfg.sessions_resolved / loop.session_id
    name = 'm06_promo'
    first = _single_business_upload(loop, 180, 'dated-original.csv', dated=True)
    original_ref, _ = _single_business_publish(loop, first, 180, initial=True)
    original_path = folder / original_ref['path']
    original_bytes = original_path.read_bytes()
    original_routes = [r for r in state.route_proposals if r['dataset'] == name]
    assert original_routes
    current = _single_business_upload(loop, 100, 'undated-second.csv')
    replaced_ref, replaced_answer = _single_business_publish(loop, current, 100)
    next_ticket = _single_business_upload(loop, 300, 'undated-third.csv')
    _single_business_publish(loop, next_ticket, 300, user='本轮第三版附件是同一业务的新版，请继续报告原合计。')
    independent = '另起独立业务，计算现行 m06_promo 的 amount 合计。'
    independent_actions = [('start_analysis', {'datasets': [name]}),
                           ('describe_dataset', {'name': name, 'sum_columns': ['amount']})]
    requests = []
    model = ReturnAuthor(independent, independent_actions, ('start_analysis', 'describe_dataset'), [], statistic='sum')
    loop.client = loop.auxiliary_llm_client = fixed_client(model, requests)
    declare_review_original(loop,original=independent)
    loop.run_turn_structured(independent)
    independent_root, = [r for r in state.answer_requirements if r.get('request_root') and r['original_text'] == independent]
    assert independent_root['business_requirement_id'] == independent_root['id'] and not independent_root.get('business_changes')
    new_measure, = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'
                    and r.get('request_requirement_id') == independent_root['id']]
    independent_answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert all(r['status'] == 'answered' for r in independent_answer['requirement_outcomes']), independent_answer['issues']
    assert any(c['value'] == 300 and any(b['receipt_id'] == new_measure['id'] for b in c['basis_refs'])
               for c in independent_answer['source_snapshot']['claims'])
    assert read_answer(loop.session_id, replaced_ref) == replaced_answer
    assert original_routes == [r for r in state.route_proposals if r['dataset'] == name]
    assert original_path.read_bytes() == original_bytes
    owner, = [r for r in state.answer_requirements if r.get('business_changes')]
    first_change, latest = owner['business_changes']
    old, new = first_change['old_identity'], latest['new_identity']
    # Archive provenance is independent of the consumer's selected business.
    loop.context.turn_requirement_ids = [independent_root['id']]
    metadata_path = folder / 'workspace_meta.json'
    metadata = json.loads(metadata_path.read_bytes())
    entries, namespace = decode_workspace_metadata(metadata)
    archive, = [n for n, r in entries.items() if r['data_identity'] == old
                and r['version_archive'].get('archived_from') == name]
    archived_routes = hydrate_refs(original_routes, trust_records=True)
    assert all(r['dataset'] == archive and r['trust_resolution']['status'] == 'unassessed' for r in archived_routes)
    assert verified_route_archive(loop.context, name, old, new) == archive
    delivery = {'kind': 'measurement', 'scope': {'datasets': [name], 'metrics': ['amount'], 'quantity': 'sum'}}
    assert trust_delivery_gap(state, delivery) is None
    assert trust_delivery_gap(state, {'kind': 'measurement', 'scope': {'datasets': [archive],
        'metrics': ['amount'], 'quantity': 'sum'}})['status'] == 'evidence_insufficient'

    reload, = [r for r in state.tool_receipts if r['id'] == first_change['reload_receipt_id']]
    root, = [r for r in state.answer_requirements if r['id'] == reload['request_requirement_id']]
    auth_path = folder / root['execution_authorization']['response_ref']['path']
    wrong_entries = deepcopy(entries)
    wrong_entries[archive]['version_archive']['archived_from'] = 'different_source'
    wrong = encode_workspace_metadata(wrong_entries, namespace['lineage'], namespace['transform_log'],
                                      lineage_known=namespace['lineage_known'])
    wrong_entries = deepcopy(entries)
    wrong_entries[name]['data_identity'] = old
    wrong_current = encode_workspace_metadata(wrong_entries, namespace['lineage'], namespace['transform_log'],
                                              lineage_known=namespace['lineage_known'])
    route_path = Path(original_routes[0]['artifact_path'])
    controls = [
        (metadata_path, json.dumps(wrong).encode()),
        (metadata_path, json.dumps(wrong_current).encode()),
        (route_path, route_path.read_bytes() + b' '),
        (folder / reload['detail_ref']['path'], b'{}'),
        (current.path, b'amount\n999\n'),
        (auth_path, b'{}'),
    ]
    for path, changed in controls:
        raw = path.read_bytes()
        proof = begin_collect_read_proof(state, loop.session_id,metadata_selection=None)
        try:
            assert trust_delivery_gap(state, delivery, read_proof=proof) is None
            path.write_bytes(changed)
            assert proof.finish() is False, path
            assert trust_delivery_gap(state, delivery)['status'] == 'evidence_insufficient', path
        finally:
            path.write_bytes(raw)
            proof.close()
    scope = original_routes[0]['source_binding']['permission_scope']
    saved_scope = deepcopy(scope)
    try:
        scope.update(phase='execution', allowed_datasets=[])
        assert trust_delivery_gap(state, delivery)['status'] == 'evidence_insufficient'
    finally:
        scope.update(saved_scope)
    assert trust_delivery_gap(state, delivery) is None
    assert any(c['value'] == 300 and c.get('target', {}).get('statistic') == 'sum'
               for c in collect_products(state, loop.session_id)[0])


@pytest.mark.parametrize('complete', [True, False])
def test_ordinary_followup_keeps_exact_history_after_three_real_uploads(engine, tmp_path, complete):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_n2_multiturn_context import ReturnAuthor, run

    loop, cfg = engine
    saved = {}
    first_request = '请将本轮附件加载为 m06_promo，并报告 amount 原合计。'
    for version, value, user in (
            (1, 100, first_request),
            (2, 200, '本轮第二版附件是同一业务的新版，请继续报告原合计。'),
            (3, 300, '本轮第三版附件是同一业务的新版，请继续报告原合计。')):
        ticket = _single_business_upload(loop, value, f'version-{version}.csv')
        ref, answer = _single_business_publish(loop, ticket, value, initial=version == 1, user=user,
            complete=complete or version != 2, pending_history=not complete and version == 3)
        path = cfg.sessions_resolved / loop.session_id / ref['path']
        saved[version] = (ref, answer, path, path.read_bytes())
    second = next(r for r in saved[2][1]['source_snapshot']['requirements']
                  if r['text'].startswith('本轮第二版附件'))
    third = next(r for r in saved[3][1]['source_snapshot']['requirements']
                 if r['text'].startswith('本轮第三版附件'))
    requests = []
    count = ('describe_dataset', {'name': 'm06_promo', 'record_count': True})
    answer = run(loop, ReturnAuthor('沿用当前三版数据，请补充记录数。', [('continue_analysis', {}), count],
        ('continue_analysis', 'describe_dataset'), [], select=first_request, statistic='rows'),
        requests, streaming=True)
    (tmp_path / 'source-followup.json').write_text(json.dumps({'answer': answer, 'requests': requests},
        ensure_ascii=False), encoding='utf-8')
    outcomes = {r['requirement_id']: r['status'] for r in answer['requirement_outcomes']}
    assert (second['id'] in outcomes) == (not complete), outcomes
    assert outcomes.get(third['id'], 'answered') == 'answered'
    if not complete:
        assert outcomes[second['id']] != 'answered'
    assert not any(issue['code']=='business_effect_missing' and
                   (second['id'] in issue['requirement_ids'] if complete else third['id'] in issue['requirement_ids'])
                   for issue in answer['issues'])
    assert any(c['target'].get('statistic') == 'rows' and c['value'] == 1
               for c in answer['source_snapshot']['claims'])
    for ref, original, path, raw in saved.values():
        assert read_answer(loop.session_id, ref) == original and path.read_bytes() == raw



@pytest.mark.parametrize('complete', [True, False], ids=['delivered', 'unresolved'])
def test_mixed_source_lineage_keeps_only_unresolved_history(engine, tmp_path, complete):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_n2_multiturn_context import ReturnAuthor, run

    loop, _ = engine
    first = '请将本轮附件加载为 m06_promo，并报告 amount 原合计。'
    second = '请把本轮附件载入 orders_v2，并将 m06_promo 业务改用这个新对象，报告 amount 合计。'
    third = '本轮附件是同一业务的新版，请回载到 orders_v2，继续报告 amount 原合计。'
    _single_business_publish(loop, _single_business_upload(loop, 100, 'mixed-one.csv'),
                             100, user=first, initial=True)
    old_ref, old_answer = _single_business_publish(loop, _single_business_upload(loop, 200, 'mixed-two.csv'),
        200, user=second, alias='orders_v2', complete=complete)
    old_root, = [r for r in old_answer['source_snapshot']['requirements'] if r['text'] == second]
    _, new_answer = _single_business_publish(loop, _single_business_upload(loop, 300, 'mixed-three.csv'),
        300, user=third, alias='orders_v2', previous_alias='orders_v2', pending_history=True)
    question = '沿用当前三版数据，请补充记录数。'
    requests = []
    followup = run(loop, ReturnAuthor(question, [('continue_analysis', {}),
        ('describe_dataset', {'name': 'orders_v2', 'record_count': True})],
        ('continue_analysis', 'describe_dataset'), [], select=first, statistic='rows'),
        requests, streaming=True)
    (tmp_path / 'mixed-source-lineage.json').write_text(json.dumps({
        'requests': requests, 'previous': old_answer, 'latest': new_answer, 'followup': followup},
        ensure_ascii=False), encoding='utf-8')
    for answer in (new_answer, followup):
        outcomes = {r['requirement_id']: r['status'] for r in answer['requirement_outcomes']}
        assert outcomes.get(old_root['id']) == (None if complete else 'partial'), outcomes
        missing_effect = any(issue['code'] == 'business_effect_missing' and old_root['id'] in issue['requirement_ids']
                             for issue in answer['issues'])
        assert missing_effect is not complete
    assert read_answer(loop.session_id, old_ref) == old_answer


def _single_business_probe(loop, ticket, *, proposed_target='m06_promo'):
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    from uuid import uuid4
    loop._reset_turn_tracking()
    user = '本轮附件是同一业务数据的新版，请继续报告原合计。'
    request_id = 'msg_' + uuid4().hex
    assert all(m.get('request_id') != request_id for m in loop.messages)
    loop.messages.append({'role': 'user', 'content': user, 'request_id': request_id})
    loop._prepare_analysis_turn(user)
    author = authorize_existing_request(loop, permitted=('reload_data',), proposed=[
        ToolCall('probe_reload', 'reload_data', {'source': 'upload:' + ticket.upload_id, 'name': proposed_target})])
    assert author.requests[0]['current_uploads']['request_id'] == request_id
    kernel_request_frame(loop, ['ask_user_question', 'reload_data', 'replace_current_analysis_source'])
    _publication_owner.publication_prompt(loop)
    frame = kernel_request_frame(loop, ['ask_user_question', 'reload_data', 'replace_current_analysis_source'])
    assert frame.request_id == request_id
    uploads = json.loads(frame.view_json)['current_uploads']['uploads']
    assert [u['upload_id'] for u in uploads] == [ticket.upload_id]
    return frame


def _measure_single_business_reads(monkeypatch):
    """Observe delegated real reads/hashes; no speed threshold or fake proof."""
    import hashlib
    import time
    from pathlib import Path
    import data_agent.session.uploads as uploads
    original = uploads._object_single_business_source
    measurements = []
    def measured(*args, **kwargs):
        sample = {'read_calls': 0, 'read_bytes': 0, 'hash_calls': 0, 'hash_bytes': 0}
        read_bytes, read_text, sha256 = Path.read_bytes, Path.read_text, hashlib.sha256
        def binary(path):
            raw = read_bytes(path)
            sample['read_calls'] += 1
            sample['read_bytes'] += len(raw)
            return raw
        def textual(path, *a, **kw):
            content = read_text(path, *a, **kw)
            sample['read_calls'] += 1
            sample['read_bytes'] += path.stat().st_size
            return content
        class Hash:
            def __init__(self, value): self.value = value
            def update(self, value):
                sample['hash_bytes'] += len(value)
                return self.value.update(value)
            def __getattr__(self, key): return getattr(self.value, key)
        def hashing(value=b'', *a, **kw):
            sample['hash_calls'] += 1
            sample['hash_bytes'] += len(value)
            return Hash(sha256(value, *a, **kw))
        wall, cpu = time.perf_counter(), time.process_time()
        with monkeypatch.context() as patch:
            patch.setattr(Path, 'read_bytes', binary)
            patch.setattr(Path, 'read_text', textual)
            patch.setattr(hashlib, 'sha256', hashing)
            result = original(*args, **kwargs)
        sample.update(wall_seconds=time.perf_counter()-wall, cpu_seconds=time.process_time()-cpu,
                      result=result, offered_count=len(args[2]), own_input=kwargs.get('own_input') is not None)
        measurements.append(sample)
        return result
    monkeypatch.setattr(uploads, '_object_single_business_source', measured)
    return measurements


def test_single_business_three_real_versions_cold_recovery_and_broken_frozen_edge(engine, tmp_path, monkeypatch, record_property):
    # Preserve the original node. Each corruption owns a fresh real setup and
    # its first native call; the production repeated-error guard stays intact.
    _single_business_versions_and_one_frozen_edge_fault(engine, tmp_path, monkeypatch, record_property, 'duplicate')


@pytest.mark.parametrize('fault', ['order', 'missing', 'changed'])
def test_single_business_remaining_frozen_edge_faults(engine, tmp_path, monkeypatch, record_property, fault):
    _single_business_versions_and_one_frozen_edge_fault(engine, tmp_path, monkeypatch, record_property, fault)


def _single_business_versions_and_one_frozen_edge_fault(engine, tmp_path, monkeypatch, record_property, fault):
    from contextvars import Context
    from data_agent.agent.context import use_agent_context, get_current_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.web.agent_manager import AgentManager
    from pathlib import Path
    import hashlib
    assert fault in {'duplicate', 'order', 'missing', 'changed'}
    measurements = _measure_single_business_reads(monkeypatch)
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'version-one.csv')
    reference, answer = _single_business_publish(loop, first, 100, initial=True)
    assert answer['audit_status'] == 'reviewed'
    initial_load, = [e for e in answer['source_snapshot']['effects']
                     if e['action'] == 'load_data' and e['object']['name'] == 'm06_promo']
    accepted = [row for row in answer['render_trace'] if row['disposition'] == 'accepted']
    displayed = {row.get('ref') for row in accepted if row['kind'] == 'claim'}
    assert any(c['id'] in displayed and c['target'].get('statistic') == 'sum' and c['value'] == 100
               for c in answer['source_snapshot']['claims'])
    assert all(row.get('ref') != initial_load['id'] and initial_load['id'] not in row.get('evidence_refs', [])
               for row in accepted)
    originals = {cfg.sessions_resolved / loop.session_id / reference['path']:
                 (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()}
    originals[first.path] = first.path.read_bytes()
    first_identity = deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
    second = _single_business_upload(loop, 200, 'version-two.csv')
    reference, _ = _single_business_publish(loop, second, 200)
    originals[cfg.sessions_resolved / loop.session_id / reference['path']] = (
        cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    originals[second.path] = second.path.read_bytes()
    # Reuse the original loaded ticket through its public reference. Do not
    # reattach/ingest it, which is a separate retry/scope transaction.
    reference, _ = _single_business_publish(loop, first, 100,
        user='请将 version-one.csv 恢复到 m06_promo，再报告 amount 原合计。')
    restored = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'reload_data']
    assert len(restored) == 2 and restored[-1]['arguments']['source'] == 'upload:' + first.upload_id
    assert loop.client.authorization_requests[0]['current_uploads'] == {}
    assert loop._publication_request_view['current_uploads'] == {}
    assert loop.context.workspace._publication_data_identity('m06_promo') == first_identity
    originals[cfg.sessions_resolved / loop.session_id / reference['path']] = (
        cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    parent = get_current_context()
    def cold_third():
        cold = AgentManager(client_factory=lambda **kw: object(), auxiliary_client_factory=lambda: object()).get_or_create(session_id=loop.session_id)
        assert cold is not loop
        with use_agent_context(cold.context):
            third = _single_business_upload(cold, 300, 'version-three.csv')
            originals[third.path] = third.path.read_bytes()
            prior = list(cold._current_uploads['prior_objects'])
            assert {'version-one', 'version-two', 'm06_promo'}.issubset(prior)
            _single_business_publish(cold, third, 300,original_inputs=[
                '请将 version-one.csv 恢复到 m06_promo，再报告 amount 原合计。'])
            assert len([r for r in cold.context.analysis_state.tool_receipts if r['tool_name'] == 'reload_data']) == 3
            assert len([r for r in cold.context.analysis_state.tool_receipts if r['tool_name'] == 'replace_current_analysis_source']) == 3
            owner = next(r for r in cold.context.analysis_state.answer_requirements if r['id'] ==
                         cold.context.analysis_state.active_business_requirement_id)
            assert len(owner['business_changes']) == 3
            assert owner['business_changes'][0]['old_identity'] == owner['business_changes'][1]['new_identity'] == first_identity
            assert cold.context.workspace._publication_data_identity('version-one') == first_identity
            assert cold.context.workspace._publication_data_identity('m06_promo') != first_identity
            assert read_answer(cold.session_id, list(cold.context.analysis_state.accepted_answers)[0]) == answer
            assert all(path.read_bytes() == raw for path, raw in originals.items())
            fourth = _single_business_upload(cold, 400, 'version-four.csv')
            originals[fourth.path] = fourth.path.read_bytes()
            assert json.loads(fourth.record_path.read_bytes())['status'] == 'claimed'
            assert not any(r.get('operation_binding',{}).get('input_file',{}).get('sha256') == fourth.sha256
                           for r in cold.context.analysis_state.tool_receipts)
            frame = _single_business_probe(cold, fourth)
            from data_agent.session.uploads import build_upload_object_binding_candidate
            from data_agent.agent.publication.contracts import ContractError
            view = json.loads(frame.view_json)
            proposal = {'source_ref': view['request_source']['message_ref'], 'relations': [{
                'upload_id': fourth.upload_id, 'relation': 'replace', 'candidates': view['current_uploads']['prior_objects']}]}
            with pytest.raises(ContractError) as unnecessary:
                build_upload_object_binding_candidate(cold, frame, proposal, turn_id='real_extra_card_proposal')
            assert unnecessary.value.code == 'upload_object_not_needed'
            state = cold.context.analysis_state
            old_edge = next(r for r in state.tool_receipts if r['tool_name'] == 'reload_data')
            path = cfg.sessions_resolved / cold.session_id / old_edge['detail_ref']['path']
            original_raw = path.read_bytes()
            original_ref = deepcopy(old_edge['detail_ref'])
            original_structured = old_edge['structured_result_sha256']
            before = deepcopy(cold.context.workspace._publication_source_identities())
            original_order = list(state.tool_receipts)
            if fault == 'duplicate':
                # The same genuine event cannot occur twice in the source proof.
                state.tool_receipts.append(deepcopy(old_edge))
                try:
                    failed, result = native_tool_receipt(cold, 'automatic', 'reload_data', {'source': 'upload:' + fourth.upload_id, 'name': 'm06_promo'})
                    assert not failed and result['code'] == 'upload_object_selection', result
                finally:
                    state.tool_receipts[:] = original_order
                    state.save()
            elif fault == 'order':
                # Full-state repetition is legitimate; reversing real input/replace
                # event order is not. No receipt/effect result is stubbed here.
                replace_edge = next(r for r in state.tool_receipts if r['tool_name'] == 'replace_current_analysis_source')
                input_index, replace_index = state.tool_receipts.index(old_edge), state.tool_receipts.index(replace_edge)
                state.tool_receipts[input_index], state.tool_receipts[replace_index] = replace_edge, old_edge
                try:
                    failed, result = native_tool_receipt(cold, 'automatic', 'reload_data', {'source': 'upload:' + fourth.upload_id, 'name': 'm06_promo'})
                    assert not failed and result['code'] == 'upload_object_selection', result
                finally:
                    state.tool_receipts[:] = original_order
                    state.save()
            elif fault == 'missing':
                # Missing real required edge: old current-version resolver cannot rescue it.
                path.unlink()
                try:
                    failed, result = native_tool_receipt(cold, 'automatic', 'reload_data', {'source': 'upload:' + fourth.upload_id, 'name': 'm06_promo'})
                    assert not failed and result['code'] == 'upload_object_selection', result
                finally:
                    path.write_bytes(original_raw)
            elif fault == 'changed':
                # Rehash a real altered original/ref: the immutable accepted structured effect still rejects it.
                altered = json.loads(original_raw)
                altered['message'] = 'changed original source observation'
                changed = json.dumps(altered, ensure_ascii=False, indent=2).encode()
                path.write_bytes(changed)
                old_edge['detail_ref']['sha256'] = 'sha256:' + hashlib.sha256(changed).hexdigest()
                old_edge['structured_result_sha256'] = 'sha256:' + hashlib.sha256(json.dumps(
                    altered, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
                try:
                    failed, result = native_tool_receipt(cold, 'automatic', 'reload_data', {'source': 'upload:' + fourth.upload_id, 'name': 'm06_promo'})
                    assert not failed and result['code'] == 'upload_object_selection', result
                finally:
                    path.write_bytes(original_raw)
                    old_edge['detail_ref'] = original_ref
                    old_edge['structured_result_sha256'] = original_structured
                    state.save()
            assert cold.context.workspace._publication_source_identities() == before
            assert all(path.read_bytes() == raw for path, raw in originals.items())
            assert not confirmation_runtime.confirmation_service(cold)._store(cold.session_id).read_only().records
    Context().run(cold_third)
    assert get_current_context() is parent
    assert measurements and any(m['result'] == 'm06_promo' and m['own_input'] for m in measurements)
    record_property('single_business_proof_read_cost', json.dumps(measurements))


@pytest.mark.parametrize('fault', ['wrong_target', 'wrong_format', 'duplicate_name', 'unrelated_request', 'denied', 'ticket_bytes'])
def test_terminal_historical_reload_rejects_unsupported_proposals(engine, tmp_path, fault):
    from collections import Counter
    from data_agent.llm.client import Response, ToolCall
    from tests.test_n2_multiturn_context import fixed_client
    from tests.support.execution_authorization import is_authorization_request

    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'version-one.csv')
    _single_business_publish(loop, first, 100, initial=True)
    second_name = first.filename if fault == 'duplicate_name' else 'version-two.csv'
    second = _single_business_upload(loop, 200, second_name)
    _single_business_publish(loop, second, 200)
    state = loop.context.analysis_state
    identities = loop.context.workspace._publication_source_identities()
    owner = next(r for r in state.answer_requirements if r['id'] == state.active_business_requirement_id)
    changes = deepcopy(owner['business_changes'])
    counts = Counter(r['tool_name'] for r in state.tool_receipts)
    original_answers = {ref['path']: (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes()
                        for ref in state.accepted_answers}
    original_receipts=deepcopy(state.tool_receipts)
    if fault == 'ticket_bytes':
        first.path.write_bytes(b'amount\n999\n')
    permitted = ('tool_search',) if fault == 'denied' else ('tool_search', 'reload_data')
    arguments = {'source': 'upload:' + first.upload_id, 'name': 'm06_promo'}
    if fault == 'wrong_target':
        arguments['name'] = second.filename.removesuffix('.csv')
    if fault == 'wrong_format':
        arguments['fmt'] = 'tsv'

    class RejectedReload(_NativeProductModel):
        dispatched = False

        def chat(self, messages, system='', tools=None, **kwargs):
            if self.dispatched or is_authorization_request(tools):
                return super().chat(messages, system=system, tools=tools, **kwargs)
            self.dispatched = True
            return Response(tool_calls=[ToolCall('bad_old_reload', 'reload_data', arguments)])

    author = RejectedReload('', None, None, None, [], terminal_content=[], authorization_permissions=permitted)
    author.authorization_files=[{'path':'upload:'+first.upload_id,'sha256':'sha256:'+first.sha256.removeprefix('sha256:')}]
    if fault=='unrelated_request':author.authorization_permissions='none'
    requests = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    prompt = ('只解释右偏分布。' if fault == 'unrelated_request' else
              '请将 version-one.csv 恢复到 m06_promo，再报告 amount 原合计。')
    # Make the real discovery route observable before the intentionally bad call.
    original_chat = author.chat
    searched = False
    def search_then_propose(messages, system='', tools=None, **kwargs):
        nonlocal searched
        if not searched and not is_authorization_request(tools):
            searched = True
            return Response(tool_calls=[ToolCall('find_historical_reload', 'tool_search', {'keyword': 'reload_data'})])
        return original_chat(messages, system=system, tools=tools, **kwargs)
    author.chat = search_then_propose
    declare_review_original(loop,original=prompt)
    list(loop.stream_turn(prompt))
    assert author.dispatched
    main = [r for r in requests if r['purpose'] == 'main']
    offers = [t['function'] for r in main for t in r.get('tools', []) if t['function']['name'] == 'reload_data']
    if fault in {'wrong_target', 'wrong_format'}:
        assert offers
        for offer in offers:
            props = offer['parameters']['properties']
            assert props['source']['enum'] == ['upload:' + first.upload_id]
            assert props['name']['enum'] == ['m06_promo']
        assert any(m.get('tool_issue', {}).get('code') == 'upload_object_selection' for m in loop.messages)
    else:
        # Registry discovery keeps the current metadata visible. The actual
        # resource/action grant, rather than hiding the tool, owns refusal.
        assert offers
        expected = 'execution_not_authorized' if fault in {'denied','unrelated_request','ticket_bytes'} else 'upload_object_origin'
        assert any(m.get('tool_issue', {}).get('code') == expected for m in loop.messages)
    if fault=='ticket_bytes':
        from data_agent.session.uploads import resolve_upload_source_reference
        from data_agent.agent.publication.contracts import ContractError
        assert first.path.read_bytes()!=b'amount\n100\n'
        with pytest.raises(ContractError) as refused:resolve_upload_source_reference(loop.context,first.upload_id)
        assert refused.value.code=='upload_object_ticket'
    assert Counter(r['tool_name'] for r in state.tool_receipts)['reload_data'] == counts['reload_data']
    assert loop.context.workspace._publication_source_identities() == identities
    assert next(r for r in state.answer_requirements if r['id'] == owner['id'])['business_changes'] == changes
    assert all(next(r for r in state.tool_receipts if r['id']==old['id'])==old for old in original_receipts)
    assert all(r['tool_name']=='tool_search' for r in state.tool_receipts if r['id'] not in {old['id'] for old in original_receipts})
    assert all((cfg.sessions_resolved / loop.session_id / path).read_bytes() == raw
               for path, raw in original_answers.items())
    (tmp_path / 'historical-reload-refusal-sdk.json').write_text(
        json.dumps(requests, ensure_ascii=False), encoding='utf-8')


def test_explicit_historical_reload_returns_to_a_after_b_closes(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'version-one.csv')
    _single_business_publish(loop, first, 100, initial=True)
    second = _single_business_upload(loop, 200, 'version-two.csv')
    _single_business_publish(loop, second, 200)
    _single_business_upload(loop, 900, 'independent.csv')
    model = _NativeProductModel('', None, None, None, [], [
        ('start_analysis', {'datasets': ['independent']}),
        ('describe_dataset', {'name': 'independent', 'record_count': False, 'sum_columns': ['amount']})],
        expected_root_kind='result', terminal_content=[],
        product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}],
        authorization_permissions=('tool_search', 'start_analysis', 'describe_dataset'))
    model.authorization_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['business_change','inspection'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['independent']],
        'operations':['business_change','inspection'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[{'operation':'business_change','methods':['start_analysis']},
            {'operation':'inspection','methods':['describe_dataset']}],
        'answer_refs':[],
        'output_limits':[]}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='新建独立业务，只报告 independent 的 amount 合计。')
    assert not loop.run_turn_structured('新建独立业务，只报告 independent 的 amount 合计。').execution_notice
    state = loop.context.analysis_state
    b = state.active_business_requirement_id
    latest = state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / latest['path']
    original_b = path.read_bytes()
    scope = loop.context.workspace_scope
    assert scope.phase == 'execution' and 'm06_promo' not in scope.allowed_datasets
    assert scope.allowed_datasets == {'independent'}
    receipt, = [r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset'
                and r.get('request_requirement_id') == b]
    independent_answer = read_answer(loop.session_id, latest)
    assert all(o['status'] == 'answered' for o in independent_answer['requirement_outcomes'])
    assert any(c['value'] == 900 and c['scope']['dataset'] == 'independent'
               and any(p['receipt_id'] == receipt['id'] for p in c['basis_refs'])
               for c in independent_answer['source_snapshot']['claims'])

    _single_business_publish(loop, first, 100,
        user='回到原订单业务，把 version-one.csv 恢复到 m06_promo，再报告 amount 原合计。')
    assert state.active_business_requirement_id != b
    assert path.read_bytes() == original_b
    assert not next(r for r in state.answer_requirements if r['id'] == b).get('business_changes')


def test_single_business_same_value_other_ticket_keeps_full_choice_and_selected_other_preserves_m06(engine, tmp_path, monkeypatch, record_property):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.uploads import build_upload_object_binding_candidate
    measurements = _measure_single_business_reads(monkeypatch)
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'version-one.csv')
    ref, old_answer = _single_business_publish(loop, first, 100, initial=True)
    before = deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
    answer_path = cfg.sessions_resolved / loop.session_id / ref['path']
    answer_bytes = answer_path.read_bytes()
    other = _single_business_upload(loop, 100, 'other-source.csv')
    assert other.sha256 == first.sha256 and other.path != first.path
    assert loop.context.workspace._publication_data_identity('other-source') != before
    replacement = _single_business_upload(loop, 200, 'replacement.csv')
    frame = _single_business_probe(loop, replacement, proposed_target='other-source')
    view = json.loads(frame.view_json)
    prior = view['current_uploads']['prior_objects']
    assert set(prior) == {'m06_promo', 'version-one', 'other-source'}
    proposal = {'source_ref': view['request_source']['message_ref'], 'relations': [{
        'upload_id': replacement.upload_id, 'relation': 'replace', 'candidates': prior}]}
    candidate = build_upload_object_binding_candidate(loop, frame, proposal, turn_id='real_independent_source')
    assert {json.loads(o.value)[0]['dataset'] for o in candidate.options} == set(prior)
    chosen = select_binding(loop, candidate, ['other-source'])
    receipt, result = native_tool_receipt(loop, 'automatic', 'reload_data', {'source': 'upload:' + replacement.upload_id, 'name': 'other-source'})
    assert receipt and result['status'] == 'loaded', result
    assert loop.context.workspace._publication_data_identity('m06_promo') == before
    assert answer_path.read_bytes() == answer_bytes and read_answer(loop.session_id, ref) == old_answer
    assert chosen.response_id and json.loads(chosen.response)[0]['dataset'] == 'other-source'
    assert any(m['result'] is None for m in measurements)
    record_property('single_business_choice_read_cost', json.dumps(measurements))


def test_single_business_same_full_identity_used_by_second_real_business_requires_original_card(engine, tmp_path):
    from contextvars import Context
    from data_agent.agent.context import use_agent_context
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.uploads import build_upload_object_binding_candidate
    loop, _ = engine
    first = _single_business_upload(loop, 100, 'version-one.csv')
    _single_business_publish(loop, first, 100, initial=True)
    identity = deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
    model = _NativeProductModel('', None, None, None, [], [('start_analysis', {'datasets': ['m06_promo']}),
        ('describe_dataset', {'name': 'm06_promo', 'record_count': True, 'sum_columns': ['amount']})],
        expected_root_kind='result', terminal_content=[],
        product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}],
        authorization_permissions=('tool_search', 'start_analysis', 'describe_dataset'))
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='新建一个独立业务，报告 m06_promo 的 amount 原合计。')
    assert loop.run_turn_structured('新建一个独立业务，报告 m06_promo 的 amount 原合计。').content
    assert loop.context.workspace._publication_data_identity('m06_promo') == identity
    owners = [r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')
              and r.get('business_requirement_id') == r['id'] and 'm06_promo' in r.get('source_data_identities', {})]
    assert len(owners) == 2
    def renamed_second_business():
        cold = AgentManager(client_factory=lambda **kw: object(), auxiliary_client_factory=lambda: object()).get_or_create(session_id=loop.session_id)
        with use_agent_context(cold.context):
            class PublicContinue(_NativeProductModel):
                offered_task = None
                wanted_original = None
                def chat(self, messages, system='', **kwargs):
                    from tests.support.fixed_compaction import fixed_compaction_response
                    _summary_response = fixed_compaction_response(self, messages, system=system, tools=kwargs.get('tools'), **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
                    if _summary_response is not None:
                        return _summary_response
                    if '</accepted_answer_contract>\n' in system and self.actions and self.actions[0][0] == 'continue_analysis':
                        public = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                        task, = [t for t in public['business_tasks']['tasks'] if t['original_text'] == self.wanted_original]
                        self.offered_task = task['id']
                        self.actions[0][1]['task_id'] = self.offered_task
                    return super().chat(messages, system=system, **kwargs)
            # A fresh real manager has no current attachment proposal. The actual
            # derived analysis view is an ordinary preserved business source.
            preparation = PublicContinue('', None, None, None, [], [('continue_analysis', {}),
                ('transform_data', {'name': 'm06_promo', 'operation': 'select', 'columns': ['amount'], 'save_as': 'b_view'})],
                expected_root_kind='result', terminal_content=[],
                product_filters=[{'kind': 'effect', 'action': 'transform_data'}],
                authorization_permissions=('tool_search', 'continue_analysis', 'transform_data'))
            preparation.wanted_original = '新建一个独立业务，报告 m06_promo 的 amount 原合计。'
            cold.client = cold.auxiliary_llm_client = preparation
            declare_review_original(cold,original='继续第二个业务，并复制 m06_promo 的 amount 列为 b_view。')
            assert cold.run_turn_structured('继续第二个业务，并复制 m06_promo 的 amount 列为 b_view。').content
            assert preparation.offered_task and cold.context.analysis_state.active_business_requirement_id == preparation.offered_task
            assert cold.context.workspace._publication_data_identity('b_view')
            from data_agent.agent.confirmation.models import SuspendedForConfirmation

            def rename_author():
                return _NativeProductModel('', None, None, None, [], [
                    ('replace_current_analysis_source', {'data': 'm06_promo', 'replacement': 'b_view'}),
                    ('describe_dataset', {'name': 'b_view', 'record_count': True, 'sum_columns': ['amount']})],
                    expected_root_kind='result', terminal_content=[],
                    product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}],
                    authorization_permissions=('tool_search', 'replace_current_analysis_source', 'describe_dataset'))

            cold.client = cold.auxiliary_llm_client = rename_author()
            prompt = '让本业务将 m06_promo 来源改用已创建的 b_view，并报告其 amount 原合计。'
            declare_review_original(cold,original=prompt)
            suspended = cold.run_turn_structured(prompt)
            assert isinstance(suspended, SuspendedForConfirmation), suspended
            service = confirmation_runtime.confirmation_service(cold)
            card = service.get(cold.session_id, suspended.confirmation_id)
            assert card.source == 'native_business'
            assert card.resolution_params['business_task_binding']['data'] == 'm06_promo'
            assert {o.value for o in card.options} == {owner['id'] for owner in owners}
            assert not any(r['tool_name'] == 'replace_current_analysis_source'
                           for r in cold.context.analysis_state.tool_receipts)
            before_answers = len(cold.context.analysis_state.accepted_answers)
            resumed = rename_author()
            cold.client = cold.auxiliary_llm_client = resumed
            result = cold.resume_turn(card.confirmation_id, preparation.offered_task,
                                      expected_version=card.version, idempotency_key='select-b-for-source-change')
            assert result.content and not result.execution_notice
            assert not resumed.authorization_requests
            state = cold.context.analysis_state
            assert len(state.accepted_answers) == before_answers + 1
            assert service.get(cold.session_id, card.confirmation_id).response == preparation.offered_task
            assert state.active_business_requirement_id == preparation.offered_task
            changes = [c for r in state.answer_requirements for c in r.get('business_changes', [])
                       if c.get('operation') == 'replace_source' and c.get('data') == 'm06_promo' and c.get('replacement') == 'b_view']
            assert len(changes) == 1
            assert not cold.context.workspace._bound_upload_inventory()['b_view']
            continuation = PublicContinue('', None, None, None, [], [('continue_analysis', {}),
                ('describe_dataset', {'name': 'm06_promo', 'record_count': True, 'sum_columns': ['amount']})],
                expected_root_kind='result', terminal_content=[],
                product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'quantity': 'sum'}],
                authorization_permissions=('tool_search', 'continue_analysis', 'describe_dataset'))
            continuation.wanted_original = '请将本轮附件加载为 m06_promo，并报告 amount 原合计。'
            cold.client = cold.auxiliary_llm_client = continuation
            declare_review_original(cold,original='继续第一个业务，报告 m06_promo 的 amount 原合计。')
            assert cold.run_turn_structured('继续第一个业务，报告 m06_promo 的 amount 原合计。').content
            assert continuation.offered_task and state.active_business_requirement_id == continuation.offered_task
            new = _single_business_upload(cold, 200, 'replacement.csv')
            frame = _single_business_probe(cold, new)
            prior = json.loads(frame.view_json)['current_uploads']['prior_objects']
            assert set(prior) == {'version-one', 'm06_promo'}  # Complete public inventory, never cropped.
            failed, result = native_tool_receipt(cold, 'automatic', 'reload_data', {'source': 'upload:' + new.upload_id, 'name': 'm06_promo'})
            assert not failed and result['code'] == 'upload_object_selection', result
            frame = kernel_request_frame(cold, ['ask_user_question', 'reload_data'])
            view = json.loads(frame.view_json)
            candidate = build_upload_object_binding_candidate(cold, frame, {'source_ref': view['request_source']['message_ref'],
                'relations': [{'upload_id': new.upload_id, 'relation': 'replace', 'candidates': view['current_uploads']['prior_objects']}]},
                turn_id='real_historical_second_business')
            assert {json.loads(o.value)[0]['dataset'] for o in candidate.options} == set(prior)
            assert cold.context.workspace._publication_data_identity('m06_promo') == identity
    Context().run(renamed_second_business)


@pytest.mark.parametrize('explicit', [False, True])
def test_single_business_new_alias_input_never_borrows_same_name_shortcut_but_explicit_relation_remains(engine, tmp_path, explicit):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'version-one.csv')
    ref, answer = _single_business_publish(loop, first, 100, initial=True)
    identity = deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
    answer_path = cfg.sessions_resolved / loop.session_id / ref['path']
    answer_bytes = answer_path.read_bytes()
    new = _single_business_upload(loop, 200, 'replacement.csv')
    loop._reset_turn_tracking()
    user = ('请将本轮附件加载为 m06_promo_v2，并将 m06_promo 业务改用 m06_promo_v2。' if explicit else
            '本轮附件请先加载为 m06_promo_v2，再用它更新原业务；尚未选择对应的旧对象。')
    loop.messages.append({'role': 'user', 'content': user, 'request_id': 'msg_new_alias_no_d10_permission'})
    loop._prepare_analysis_turn(user)
    authorize_existing_request(loop, permitted=('tool_search', 'ask_user_question', 'load_data', 'replace_current_analysis_source'),
        proposed=[ToolCall('new_input', 'load_data', {'source': 'upload:' + new.upload_id, 'name': 'm06_promo_v2'}),
                  ToolCall('new_relation', 'replace_current_analysis_source',
                           {'data': 'm06_promo', 'replacement': 'm06_promo_v2'})])
    kernel_request_frame(loop, ['load_data', 'replace_current_analysis_source'])
    _publication_owner.publication_prompt(loop)
    frame = kernel_request_frame(loop, ['load_data', 'replace_current_analysis_source'])
    assert set(json.loads(frame.view_json)['current_uploads']['prior_objects']) == {'version-one', 'm06_promo'}
    loaded, result = native_tool_receipt(loop, 'automatic', 'load_data', {'source': 'upload:' + new.upload_id, 'name': 'm06_promo_v2'})
    assert loaded and result['status'] == 'loaded', result
    assert loop.context.workspace._publication_data_identity('m06_promo') == identity
    changed, result = native_tool_receipt(loop, 'automatic', 'replace_current_analysis_source',
        {'data': 'm06_promo', 'replacement': 'm06_promo_v2'})
    if explicit:
        assert changed and result['status'] == 'source_replaced', result
    else:
        assert not changed and result['code'] in {'upload_object_selection','execution_not_authorized'}, result
    assert loop.context.workspace._publication_data_identity('m06_promo') == identity
    assert not any(r['tool_name'] == 'reload_data' for r in loop.context.analysis_state.tool_receipts)
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records
    assert answer_path.read_bytes() == answer_bytes and read_answer(loop.session_id, ref) == answer


@pytest.mark.parametrize('wrong_source', ['other_ticket', 'ordinary_file'])
def test_selected_upload_cannot_be_consumed_through_another_actual_input(engine, tmp_path, wrong_source):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import ContractError, digest
    from data_agent.session.uploads import guard_upload_object_replacement
    loop, cfg, frame, candidate, tickets = binding_case(engine, tmp_path, upload_count=2)
    record = select_binding(loop, candidate, ['m06_promo', 'other'])
    state = loop.context.analysis_state
    original_ref = deepcopy(state.accepted_answers[0])
    original_answer = read_answer(loop.session_id, original_ref)
    original_path = cfg.sessions_resolved / loop.session_id / original_ref['path']
    original_bytes = original_path.read_bytes()
    before = deepcopy(loop.context.workspace._publication_source_identities())
    receipts = deepcopy(state.tool_receipts)
    store = cfg.sessions_resolved / loop.session_id / 'confirmations'
    confirmation_bytes = {p: p.read_bytes() for p in [store / 'events.jsonl', store / 'snapshot.json']}
    if wrong_source == 'other_ticket':
        source = 'upload:' + tickets[0].upload_id
        path = tickets[0].path
        expected_code = 'upload_object_target'
    else:
        ordinary = cfg.workspace_resolved / 'inbox' / 'ordinary-selected.csv'
        ordinary.parent.mkdir(parents=True, exist_ok=True)
        # Equal bytes do not make a workspace file the selected original ticket.
        ordinary.write_bytes(tickets[1].path.read_bytes())
        source = ordinary.name
        path = ordinary
        expected_code = 'upload_object_ticket'
    arguments = {'source':source, 'name':'other'}
    payload = path.read_bytes()
    actual_input = {'path':str(path.resolve()), 'source_id':digest(str(path.resolve())),
                    'sha256':digest(payload.decode('utf-8')), 'size':len(payload)}
    with pytest.raises(ContractError) as rejected:
        guard_upload_object_replacement(loop.context, tool_name='reload_data',
                                        arguments=arguments, input_file=actual_input, frame=frame)
    assert rejected.value.code == expected_code
    receipt, result = native_tool_receipt(loop, 'automatic', 'reload_data', arguments)
    assert not receipt and result['code'] in {expected_code, 'execution_not_authorized'}, result
    assert state.tool_receipts == receipts
    assert loop.context.workspace._publication_source_identities() == before
    assert read_answer(loop.session_id, original_ref) == original_answer
    assert original_path.read_bytes() == original_bytes
    assert all(p.read_bytes() == b for p, b in confirmation_bytes.items())
    from data_agent.session.uploads import validate_upload_object_binding_candidate
    assert validate_upload_object_binding_candidate(loop.context, record)


def test_current_upload_alias_cannot_masquerade_as_its_ticket_after_ordinary_reload(engine, tmp_path):
    import hashlib
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    user = '请将本轮附件替换 m06_promo，再继续报告原合计。'
    loop, cfg, frame, _, tickets = binding_case(engine, tmp_path, user=user, build_card=False, permitted=None)
    alias = json.loads(frame.view_json)['current_uploads']['uploads'][0]['dataset']
    assert alias not in {'m06_promo', 'other'}
    state = loop.context.analysis_state
    owner_id = state.active_business_requirement_id
    owner_before = deepcopy(next(r for r in state.answer_requirements if r['id'] == owner_id))
    target_before = deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
    original_ref = deepcopy(state.accepted_answers[0])
    original_answer = read_answer(loop.session_id, original_ref)
    original_bytes = (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes()
    ordinary = cfg.workspace_resolved / 'inbox' / 'different-materialization.csv'
    ordinary.parent.mkdir(parents=True, exist_ok=True)
    ordinary.write_text('amount\n777\n', encoding='utf-8')
    authorize_existing_request(loop,
        permitted=('reload_data', 'replace_current_analysis_source'),
        proposed=[ToolCall('ordinary_reload', 'reload_data', {'source': ordinary.name, 'name': alias}),
                  ToolCall('ticket_relation', 'replace_current_analysis_source',
                           {'data': 'm06_promo', 'replacement': alias})],
        files=[{'path':str(ordinary),'sha256':'sha256:'+hashlib.sha256(ordinary.read_bytes()).hexdigest()}])
    loaded, result = native_tool_receipt(loop, 'automatic', 'reload_data', {'source': ordinary.name, 'name': alias})
    assert loaded and result['status'] == 'loaded', result
    actual = next(r for r in state.tool_receipts if r['id'] == loaded)
    assert actual['operation_binding']['input_file']['sha256'] != tickets[0].sha256
    assert result['data_identity']['source_origins'][0]['kind'] == 'file_input'
    assert loop.context.workspace._publication_data_identity('m06_promo') == target_before
    changed, result = native_tool_receipt(loop, 'automatic', 'replace_current_analysis_source',
        {'data': 'm06_promo', 'replacement': alias})
    assert not changed and result['code'] == 'upload_object_input', result
    assert next(r for r in state.answer_requirements if r['id'] == owner_id) == owner_before
    assert loop.context.workspace._publication_data_identity('m06_promo') == target_before
    assert not any(r['tool_name'] == 'replace_current_analysis_source' for r in state.tool_receipts)
    assert read_answer(loop.session_id, original_ref) == original_answer
    assert (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes() == original_bytes
    assert not confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records


@pytest.mark.parametrize('fault',['valid','missing_archive','bad_result','bad_dispatch','other_same_bytes'])
def test_historical_offer_uses_actual_reload_archive_not_ticket_loaded_flags(engine,fault):
    from data_agent.session.uploads import historical_reload_offer
    from data_agent.agent.publication.source_archives import verified_route_archive
    from tests.support.source_units import unit_request
    from data_agent.agent.context import use_agent_context
    loop,cfg=engine
    first=_single_business_upload(loop,100,'proved-original.csv')
    first_ref,_=_single_business_publish(loop,first,100,initial=True)
    second=_single_business_upload(loop,200,'proved-replacement.csv')
    second_ref,_=_single_business_publish(loop,second,200)
    state=loop.context.analysis_state
    owner=next(r for r in state.answer_requirements if r.get('business_changes'))
    change,=owner['business_changes'];old,new=change['old_identity'],change['new_identity']
    originals={ref['path']:(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes() for ref in (first_ref,second_ref)}
    record_path=first.record_path;record_raw=record_path.read_bytes();record=json.loads(record_raw)
    assert record['status']=='claimed' and not record.get('dataset_name')
    archive=verified_route_archive(loop.context,'m06_promo',old,new);assert archive
    receipt=next(r for r in state.tool_receipts if r['id']==change['reload_receipt_id'])
    if fault=='missing_archive':
        from data_agent.session.workspace import _read_persisted_snapshot
        snapshot=_read_persisted_snapshot(loop.session_id,archive);assert snapshot is not None
        # Remove the real archive bytes named by its actual metadata, without
        # altering the active replacement or fabricating another old version.
        data=(cfg.sessions_resolved/loop.session_id/'data').resolve()
        backups=[(data/(archive+suffix)).resolve() for suffix in ('.parquet','.pkl')]
        assert any(path.is_file() for path in backups)
        for path in backups:
            assert path.parent==data
            if path.is_file():path.unlink()
        assert _read_persisted_snapshot(loop.session_id,archive) is None
    elif fault in {'bad_result','bad_dispatch'}:
        reference=receipt['detail_ref' if fault=='bad_result' else 'execution_binding_ref']
        path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes();path.write_bytes(raw+b' ')
    elif fault=='other_same_bytes':
        other=_single_business_upload(loop,100,'same-bytes-unexecuted.csv')
        assert other.sha256==first.sha256 and other.upload_id!=first.upload_id
        first=other
    original=f'把 {first.filename} 恢复到 m06_promo，再报告 amount 原合计。'
    with use_agent_context(loop.context):
        root=unit_request(loop,original)
        offered=historical_reload_offer(loop,root,loop.context.workspace_scope)
    if fault=='valid':
        assert offered=={'source':'upload:'+first.upload_id,'name':'m06_promo'}
        before={r['id'] for r in state.tool_receipts}
        _single_business_publish(loop,first,100,user=original)
        assert loop.context.workspace._publication_data_identity('m06_promo')==old
        new_receipts=[r for r in state.tool_receipts if r['id'] not in before and r['tool_name']=='reload_data']
        assert len(new_receipts)==1 and new_receipts[0]['method_parameters']['source']=='upload:'+first.upload_id
        assert len(loop.client.authorization_requests)==1
    else:
        assert offered is None and loop.context.workspace._publication_data_identity('m06_promo')==new
    assert record_path.read_bytes()==record_raw
    assert all((cfg.sessions_resolved/loop.session_id/path).read_bytes()==raw for path,raw in originals.items())
