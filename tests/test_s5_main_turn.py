from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
"""Current main-client -> original plan/tool/receipt -> public M05 contracts."""
from tests.support.rendered_text import span_text
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
import io
import json
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine


def _events(response):
    return [(block.split("\n", 1)[0][7:], json.loads(block.split("\ndata: ", 1)[1]))
            for block in response.get_data(as_text=True).split("\n\n") if block.startswith("event:")]


@pytest.mark.parametrize('actual_capacity', [False, True])
@pytest.mark.parametrize('proposal_fault', [None, 'producer_scope_once'])
def test_m05_actual_main_client_app_two_turns_preview_reuse_refresh_and_export(engine, monkeypatch, tmp_path, actual_capacity, proposal_fault):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.m05_transport import M05Transport, _original_prompts

    _, cfg = engine
    from data_agent.agent.publication.service import PublicationService
    host_reviews = []
    evaluate = PublicationService._evaluate_review
    def observe_host_review(service, request):
        host_reviews.append(deepcopy(request))
        return evaluate(service, request)
    monkeypatch.setattr(PublicationService, '_evaluate_review', observe_host_review)
    if actual_capacity:
        # Replay the actual prior frozen non-secret configuration; keep the
        # suite's synthetic tokenizer/capacity out of this check. Restore it at
        # fixture teardown so the case cannot affect independent tests.
        from pathlib import Path
        frozen=json.loads(Path('tests/fixtures/s5-refactor-diag07/manifest.json').read_text('utf-8'))['original_endpoint_capacity']
        for field in ('model_context_tokens','model_max_input_tokens','model_max_output_tokens','model_tokenizer'):
            monkeypatch.setattr(cfg,field,frozen[field])
    app = create_app()
    early = []
    def observe():
        from contextvars import Context
        def independent_get():
            with app.test_client() as http:
                view = http.get('/api/sessions/m05_current/trust').get_json()
                early.append(view)
        Context().run(independent_get)
    replay = M05Transport(before_final=observe, fault=proposal_fault, original_calculation=_original_prompts()[0])
    from tests.support.sdk_roundtrip import observe_roundtrips, assert_valid_roundtrips
    transport, sdk_rows = observe_roundtrips(monkeypatch, replay)
    main = LLMClient(model_id="openai/glm-5.3" if actual_capacity else "private/m05-offline",
        max_tokens=65536 if actual_capacity else 4096, transport=transport, request_policy=ONE_SHOT)
    app.config['agent_manager'] = AgentManager(client_factory=lambda **_: main, auxiliary_client_factory=lambda: main.for_purpose())
    from pathlib import Path
    contract = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text(encoding='utf-8-sig'))
    prompts = contract['scenario_inputs']['M05']['prompts'][:2]
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    fixtures = tmp_path / 'original-inputs'
    fixtures.mkdir()
    _write_fixtures(fixtures)
    content = (fixtures / 'M01-sales.csv').read_bytes()
    sid = 'm05_current'
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(content), 'M01-sales.csv')}, content_type='multipart/form-data').get_json()
        first = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompts[0], 'uploads': [ticket]}))
        ends = [v for e, v in first if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', first
        state1 = json.loads((cfg.sessions_resolved / sid / 'analysis_state.json').read_text('utf-8'))
        saved1 = load_session(sid)
        original_ref = next(m['answer_ref'] for m in reversed(saved1['messages']) if m.get('answer_ref'))
        original_path = cfg.sessions_resolved / sid / original_ref['path']
        original_answer_bytes = original_path.read_bytes()
        answer1 = read_answer(sid, original_ref)
        from tests.test_s5_renderer_compact import assert_complete_current_presentation
        from tests.support.m05_transport import FIRST_CONTENT, BUSINESS_CONTENT
        assert_complete_current_presentation(answer1, FIRST_CONTENT)
        delivered = answer1['source_snapshot']['claims']
        assert any(c['value'] == 12 and c['target'].get('statistic') == 'rows' for c in delivered)
        assert any(c['value'] == 120 and c['target'].get('metric') == 'amount' and c['target'].get('statistic') == 'sum' for c in delivered)
        assert all(o['status'] == 'answered' for o in answer1['requirement_outcomes'])
        assert {p['purpose'] for p in answer1['render_trace'] if p.get('kind')=='text' and p.get('disposition')=='accepted'}=={'interpretation','limitation','conditional_action'}
        assert early and any(g['status'] == 'ready' and '12' in g['rendered_content'] and '120' in g['rendered_content']
                             for g in early[0]['workbench']['current_results'])
        second = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompts[1]}))
        ends2 = [v for e, v in second if e == 'turn_end']
        assert len(ends2) == 1 and ends2[0]['status'] == 'completed', second
        state2 = json.loads((cfg.sessions_resolved / sid / 'analysis_state.json').read_text('utf-8'))
        assert [r for r in state2['tool_receipts'] if r['tool_name'] == 'describe_dataset'] == [r for r in state1['tool_receipts'] if r['tool_name'] == 'describe_dataset']
        assert not any(r.get('source_binding', {}).get('status') == 'pending' for r in state2['answer_requirements'])
        assert not [v for e, v in second if e == 'tool_call']
        saved2 = load_session(sid)
        answer2 = read_answer(sid, next(m['answer_ref'] for m in reversed(saved2['messages']) if m.get('answer_ref')))
        assert '业务判断' in answer2['body'] and answer2['body'] != answer1['body']
        assert_complete_current_presentation(answer2, BUSINESS_CONTENT)
        published = [t for t in answer2['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted']
        assert len(published) == 2 and published[0]['start'] == published[1]['start']
        assert 'M01-sales' in span_text(answer2, published[0])
        assert not any(label in answer2['body'] for label in ('原工具计算粒度', '来源版本 M01-sales'))
        assert '12 条' in span_text(answer2, published[0]) and '120（单位未知）' in span_text(answer2, published[1])
        assert '新版来源' not in answer2['body']
        assert all(o['status'] == 'answered' for o in answer2['requirement_outcomes'])
        requirements=answer2['source_snapshot']['requirements']
        result=next(r for r in requirements if not r.get('answer_style'))
        presentation=next(r for r in requirements if r.get('answer_style'))
        assert len(result['context_claim_ids'])>2
        selected_ids={t['ref'] for t in answer1['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
        assert len(selected_ids)==2 and set(presentation['context_claim_ids'])==selected_ids
        assert presentation['answer_style']['source_requirement_ids']==[result['id']]
        assert selected_ids=={t['ref'] for t in published}
        assert selected_ids==set(result['context_claim_ids']).intersection(selected_ids)
        original_claims={c['id']:c for c in answer1['source_snapshot']['claims']}
        current_claims={c['id']:c for c in answer2['source_snapshot']['claims']}
        assert all(current_claims[cid]==original_claims[cid] for cid in selected_ids)
        assert any(r.get('context_sources') for r in state2['answer_requirements'])
        assert all(r.get('source_answer_id') == answer1['answer_id'] for r in state2['answer_requirements'] if r.get('context_sources'))
        baseline = presentation['answer_baseline']
        original_ref = next(m['answer_ref'] for m in saved1['messages'] if m.get('answer_ref'))
        assert baseline['answer_id'] == answer1['answer_id'] and baseline['answer_ref'] == original_ref
        assert list({r['answer_baseline']['answer_id']: r['answer_baseline']
                for r in host_reviews[-1]['requirements'] if r.get('answer_baseline')}.values()) == [baseline]
        offered, = replay.main_views[-1]['reusable_answers']
        assert offered['answer_id'] == original_ref['answer_id']
        assert offered['content_sha256'] == answer1['content_sha256']
        assert 'body' not in offered
        detail = replay.main_views[-1]['answer_details']['answer_0']
        assert detail['path'] == original_ref['path']
        assert detail['expected_sha256'] == original_ref['sha256'].removeprefix('sha256:')
        assert '业务实体' in answer1['body'] and '原始数值求和' in answer1['body']
        assert '业务实体' in answer2['body'] and '原始数值求和' in answer2['body']
        assert all(day in a['body'] for a in (answer1, answer2) for day in ('2026-09-01', '2026-09-12'))
        assert not presentation['claim_ids']  # Context never adds mandatory business facts.
        assert {p['purpose'] for p in answer2['render_trace'] if p.get('kind')=='text' and p.get('disposition')=='accepted'}=={'interpretation','limitation','conditional_action'}
        assert answer1['body'] == read_answer(sid, next(m['answer_ref'] for m in saved1['messages'] if m.get('answer_ref')))['body']
        fresh = http.get(f'/api/sessions/{sid}/trust').get_json()
        assert fresh['workbench']['verified_total'] >= 2
        def assert_formal_replies():
            refreshed = http.get(f'/api/sessions/{sid}').get_json()
            replies = {m['answer_id']: m['content'] for m in refreshed['messages'] if m.get('answer_id')}
            assert replies == {a['answer_id']: a['body'] for a in (answer1, answer2)}
        from data_agent.agent.publication.renderer import Renderer
        def forbidden_render(*args, **kwargs):
            raise AssertionError('Stored formal answer must never be regenerated')
        with monkeypatch.context() as patch:
            patch.setattr(Renderer, 'add_claim', forbidden_render)
            patch.setattr(Renderer, 'add', forbidden_render)
            assert read_answer(sid, original_ref) == answer1
            assert_formal_replies()
        cold = AgentManager(client_factory=lambda **_: pytest.fail('cold GET dispatched a model'),
                            auxiliary_client_factory=lambda: pytest.fail('cold GET dispatched a model'))
        warm_manager = app.config['agent_manager']
        monkeypatch.setitem(app.config, 'agent_manager', cold)
        assert cold.get(sid) is None
        with monkeypatch.context() as patch:
            patch.setattr(Renderer, 'add_claim', forbidden_render)
            patch.setattr(Renderer, 'add', forbidden_render)
            assert read_answer(sid, original_ref) == answer1
            assert_formal_replies()
        assert original_path.read_bytes() == original_answer_bytes
        from tests.test_s5_renderer_compact import assert_current_stored_read_controls
        assert_current_stored_read_controls(sid, original_ref, original_answer_bytes, cfg.sessions_resolved)
        from data_agent.agent.publication import native
        def forbidden_reexecution(**_):
            raise AssertionError('GET must not recompute a verified product')
        with monkeypatch.context() as patch:
            patch.setattr(native, 'resolve_native_products', forbidden_reexecution)
            assert http.get(f'/api/sessions/{sid}/trust').get_json()['workbench']['verified_total'] >= 2
        exported = http.post(f'/api/sessions/{sid}/export-reply', json={'reply_id': ends2[0]['reply_id'], 'format': 'markdown'}).get_json()
        assert exported.get('artifact_path'), exported
        from scripts.testing.p08_scenario_audit import _export_content_matches
        import hashlib
        run_dir = cfg.sessions_resolved.parent
        download = http.get('/api/files/' + exported['artifact_path'])
        assert download.status_code == 200
        raw_export = download.data
        assert raw_export == (run_dir/exported['artifact_path']).read_bytes()
        export_rows = [{'session_id':sid,'turn':2,'terminal':'completed','terminal_payload':{'reply_id':ends2[0]['reply_id']}},
            {'session_id':sid,'turn':2,'action':'export_reply_markdown','reply_id':ends2[0]['reply_id'],
             'accepted_answer_ids':[answer2['answer_id']], 'response':exported,
             'download_sha256':'sha256:'+hashlib.sha256(raw_export).hexdigest()}]
        (run_dir/'http-matrix.jsonl').write_text('\n'.join(json.dumps(r) for r in export_rows),'utf-8')
        assert _export_content_matches(cfg.sessions_resolved/sid, ['export_reply_markdown'], [{'turn':2,'format':'markdown'}])[0]
        monkeypatch.setitem(app.config, 'agent_manager', warm_manager)
        product_receipt = next(r for r in state2['tool_receipts'] if r.get('product_ref'))
        original_path = cfg.sessions_resolved / sid / product_receipt['detail_ref']['path']
        original_bytes = original_path.read_bytes()
        (tmp_path / 'original-result-before-fault.bin').write_bytes(original_bytes)
        try:
            original_path.write_bytes(original_bytes + b' ')
            invalid = http.get(f'/api/sessions/{sid}/trust').get_json()['workbench']
            assert not invalid['verified_conclusions']
            assert any(g['status'] == 'stale' and g['id'] in selected_ids
                       for g in invalid['pending_findings'])
            assert not any(g['status'] == 'ready' and g['receipt_id'] == product_receipt['id']
                           for g in invalid['current_results'])
        finally:
            original_path.write_bytes(original_bytes)
    assert all(c['num_retries'] == 0 for c in replay.calls)
    assert replay.calls[0]['role']=='main'
    assert len([c for c in replay.calls if c['role']=='authorization'])==1
    assert 'describe_dataset' in next(c for c in replay.calls if c['role']=='main')['offered_tools']
    tools = [t for c in replay.calls if c['role']=='main' for t in c['tools']]
    assert tools == ['start_analysis'] + ['describe_dataset'] * (2 if proposal_fault else 1) + [
        'submit_answer', 'submit_answer']
    assert replay.authorization_requests[0]['proposed_rewrite']['answer_ref'] == original_ref
    assert len([c for c in replay.calls if c['role'] == 'audit']) == 2
    assert [[p['text'] for p in r['parts'] if p['kind'] == 'request']
            for r in host_reviews] == [[prompts[0]], [prompts[1]]]
    # The old root and its exact proof stay outside the new semantic vote.
    assert baseline['answer_ref']==original_ref
    assert baseline['answer_id']==answer1['answer_id']
    assert all(o['status']=='answered' for o in answer1['requirement_outcomes'])
    assert 'inherited_answer' not in result
    assert [[p['text'] for p in r['parts'].values() if p['kind'] == 'request']
            for r in replay.audit_requests] == [[prompts[0]], [prompts[1]]]
    assert any(r.get('source_request') == prompts[0] for r in host_reviews[-1]['requirements'])
    assert [[p['kind'] for p in r['parts'].values()].count('text') for r in replay.audit_requests] == [3, 3]
    assert list(replay.audit_requests[-1]['parts'].values())[-1]['kind']=='style'
    assert all('answer_context' not in r for r in replay.audit_requests)
    assert_valid_roundtrips(sdk_rows)
    (tmp_path/'actual-sdk-roundtrips.json').write_text(json.dumps(sdk_rows,ensure_ascii=False,default=str), 'utf-8')


@pytest.mark.parametrize('capacity_refusal', [False, True], ids=['repair', 'capacity'])
def test_original_m05_all_five_rewrites_select_the_first_formal_answer(engine, tmp_path, monkeypatch, capacity_refusal):
    from pathlib import Path
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT, RequestCapacityError
    from data_agent.session.history import load_session
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from tests.support.m05_transport import M05Transport, _original_prompts
    from tests.test_shared_contract_normal_chains import _cold_refresh_export

    _, cfg = engine
    spec = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']
    assets = tmp_path / 'original-inputs'
    assets.mkdir()
    _write_fixtures(assets)
    author = M05Transport(fault='rewrite_repair', original_calculation=_original_prompts()[0])
    client = LLMClient(model_id='private/m05-offline', max_tokens=4096, transport=author, request_policy=ONE_SHOT)
    app = create_app()
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=client.for_purpose)
    app.config['agent_manager'] = manager
    sid = 'm05_all_styles'
    if capacity_refusal:
        prepare = AgentLoop._prepare_provider_request

        def refuse_repair(loop):
            if loop._terminal_repair is not None:
                raise RequestCapacityError('request_context_capacity', 'B request refused before SDK dispatch')
            return prepare(loop)

        monkeypatch.setattr(AgentLoop, '_prepare_provider_request', refuse_repair)
    styles = [None, 'business', 'analyst', 'manager', 'plain', 'technical']
    lead = ['事实解读', '业务判断', '分析口径', '决策条件', '大白话', '计算方法']
    answers = []
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO((assets / spec['fixtures'][0]).read_bytes()),
                                                       spec['fixtures'][0])}, content_type='multipart/form-data')
        assert ticket.status_code == 200
        for number, prompt in enumerate(spec['prompts']):
            before = tuple(manager.get(sid).context.analysis_state.tool_receipts) if number else ()
            events = _events(http.post('/api/chat', json={'session_id': sid, 'message': prompt,
                **({'uploads': [ticket.get_json()]} if not number else {})}))
            (tmp_path / f'turn-{number+1}.json').write_text(json.dumps(events, ensure_ascii=False), 'utf-8')
            terminal, = [v for e, v in events if e == 'turn_end']
            assert terminal['status'] == 'completed', events
            message, = [m for m in load_session(sid)['messages'] if m.get('reply_id') == terminal['reply_id']
                        and m.get('answer_ref')]
            answer = read_answer(sid, message['answer_ref'])
            if capacity_refusal and number == 1:
                original_ref, _, original_facts = answers[0]
                assert answer['body'] == terminal['reply_content']
                assert answer['audit_status'] == 'unavailable'
                assert answer['submission_trace']['repair_capacity_refusal']['code'] == 'request_context_capacity'
                current_ids = {r['id'] for r in answer['source_snapshot']['requirements']
                               if r['source_turn'] != answers[0][1]['source_snapshot']['requirements'][0]['source_turn']}
                current = [o for o in answer['requirement_outcomes'] if o['requirement_id'] in current_ids]
                assert current and all(o['status'] != 'answered' for o in current)
                rewritten, = [r for r in answer['source_snapshot']['requirements'] if r.get('answer_style')]
                assert rewritten['answer_baseline']['answer_id'] == original_ref['answer_id']
                assert {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim'
                        and t['disposition'] == 'accepted'} == set(original_facts)
                assert manager.get(sid).context.analysis_state.tool_receipts == list(before)
                assert not author.rewrite_repairs and len(author.audit_requests) == 1
                assert original_bytes == (cfg.sessions_resolved / sid / original_ref['path']).read_bytes()
                assert _cold_refresh_export(cfg, sid, message, answer)['export_sha256']
                return
            assert answer['body'] == terminal['reply_content'] and lead[number] in answer['body']
            assert answer['audit_status'] == 'reviewed' and all(o['status'] == 'answered' for o in answer['requirement_outcomes']), answer['issues']
            assert all(marker in answer['body'] for marker in ('2026-09-01', '2026-09-12', '单位未知', '原始数值求和'))
            refs = {r['ref'] for r in answer['render_trace'] if r['kind'] == 'claim' and r['disposition'] == 'accepted'}
            selected = {c['id']: c for c in answer['source_snapshot']['claims'] if c['id'] in refs}
            assert {c['value'] for c in selected.values()} == {12, 120}
            receipts = manager.get(sid).context.analysis_state.tool_receipts
            if number:
                original_ref, _, original = answers[0]
                rewritten, = [r for r in answer['source_snapshot']['requirements'] if r.get('answer_style')]
                assert rewritten['answer_style']['style'] == styles[number]
                assert rewritten['answer_baseline']['answer_id'] == original_ref['answer_id']
                assert selected == original
                assert receipts == list(before)
                assert not [v for e, v in events if e == 'tool_call']
                assert original_bytes == (cfg.sessions_resolved / sid / original_ref['path']).read_bytes()
            else:
                original_bytes = (cfg.sessions_resolved / sid / message['answer_ref']['path']).read_bytes()
            answers.append((message['answer_ref'], answer, selected))
    assert len({answer['body'] for _, answer, _ in answers}) == 6
    assert not capacity_refusal, 'The designated capacity-refusal rewrite was not reached.'
    assert len(author.authorization_requests) == 5 and len(author.audit_requests) == 6
    assert len(author.rewrite_arguments) == 5
    assert all(set(json.loads(arguments)) == {'source_answer', 'scope', 'audience'}
               for arguments in author.rewrite_arguments)
    assert author.rewrite_repairs == 1
    repair = answers[1][1]['submission_trace']
    assert repair['recovery_failure'] is None
    assert {issue['part_id'] for issue in repair['initial_issues']} == {'content:0'}
    assert author.rewrite_replacement['text'] in answers[1][1]['body']
    assert [[p['text'] for p in r['parts'].values() if p['kind'] == 'request']
            for r in author.audit_requests] == [[prompt] for prompt in spec['prompts']]
    for ref, answer, _ in answers:
        saved, = [m for m in load_session(sid)['messages'] if m.get('answer_ref') == ref]
        assert _cold_refresh_export(cfg, sid, saved, answer)['export_sha256']
    from data_agent.agent import workbench_view
    opened = []

    def observed_read(session_id, reference):
        opened.append(reference['answer_id'])
        return read_answer(session_id, reference)

    monkeypatch.setattr(workbench_view, 'read_answer', observed_read)
    with app.test_client() as http:
        workbench = http.get(f'/api/sessions/{sid}/trust').get_json()['workbench']
    assert opened == [answers[-1][0]['answer_id']]
    final_products = set(answers[-1][2])
    assert {c['id'] for c in workbench['verified_conclusions'] if c['id'] in final_products} == final_products
    current_opens = opened.copy()
    from data_agent.agent.analysis_state import load_analysis_state
    mixed = load_analysis_state(sid)
    mixed.workbench_answers.pop(answers[0][0]['sha256'])
    opened.clear()
    assert workbench_view.build_workbench_view(mixed) == workbench
    assert opened == [answers[0][0]['answer_id'], answers[-1][0]['answer_id']]
    assert read_answer(sid, answers[0][0]) == answers[0][1]
    (tmp_path / 'workbench-answer-opens.json').write_text(
        json.dumps({'current': current_opens, 'mixed': opened}), 'utf-8')


@pytest.mark.parametrize('fault', ['session', 'cancel', 'source', 'extra_source', 'revision', 'owner'])
def test_frame_rejects_wrong_owner_and_changes_before_acceptance(engine, fault):
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.publication.contracts import ContractError
    import pandas as pd
    loop, _ = engine
    loop._reset_turn_tracking()
    original = '计算amount总额'
    loop._begin_turn_input(original)
    loop._prepare_analysis_turn(original)
    frame = RequestFrame.capture(loop)
    loop._active_request_frame = frame
    if fault == 'session': loop.session_id = 'wrong'
    elif fault == 'cancel': loop.request_interrupt()
    elif fault == 'source': external_source_write(loop,'orders', pd.DataFrame({'amount': [999]}),restore=True)
    elif fault == 'extra_source': external_source_write(loop,'other', pd.DataFrame({'amount': [999]}),restore=True)
    elif fault == 'revision': loop.context.analysis_state.requirement_revision += 1
    else: loop._active_request_frame = deepcopy(frame)
    with pytest.raises(ContractError): frame.validate(loop)


def test_v2_is_read_only_and_model_sha_cannot_replace_host_frame():
    from data_agent.agent.publication.contracts import ContractError, PreparedDraft
    from data_agent.agent.publication.runtime import is_read_only_session
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_pipeline import snapshot
    assert is_read_only_session({'publication_schema': 'answer_bindings.v2', 'messages': []})
    assert not is_read_only_session({'publication_schema': CURRENT_ANSWER_SCHEMA, 'messages': []})
    host=snapshot(mode='consultation')
    service=PublicationService(host)
    for schema in ('answer_bindings.v2',CURRENT_ANSWER_SCHEMA):
        raw=json.dumps({'schema':schema,'snapshot_digest':'current','sections':[]})
        with pytest.raises(ContractError,match='快照'):
            service.publish(raw)
        with pytest.raises(ContractError,match='快照'):
            service.publish(PreparedDraft(raw,'current',snapshot=host,
                product_admissions={},product_owners={}))


def test_original_m05_does_not_bind_arbitrary_attachment_when_orders_are_ambiguous(engine, tmp_path):
    from pathlib import Path
    from tests.test_n2_multiturn_context import ReturnAuthor, fixed_client
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session, stage_bound_uploads
    import pandas as pd

    loop, _ = engine
    with create_app().test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(b'order_id,amount\nO01,400\n'), 'M01-sales.csv')},
                           content_type='multipart/form-data')
        assert ticket.status_code == 200
    stage_bound_uploads(loop, bind_uploads_to_session(loop.session_id, [ticket.get_json()]))
    persist_original_data(loop,'other_orders', pd.DataFrame({'order_id': ['O02'], 'amount': [999]}))
    question = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text(
        encoding='utf-8'))['scenario_inputs']['M05']['prompts'][0]
    author = ReturnAuthor(question, [('start_analysis', {'datasets': ['M01-sales']}),
        ('describe_dataset', {'name': 'M01-sales', 'record_count': True, 'sum_columns': ['amount']})],
        ('start_analysis', 'describe_dataset'), [], select=None)
    sdk = []
    loop.client = loop.auxiliary_llm_client = fixed_client(author, sdk)
    declare_review_original(loop,original=question)
    events = list(loop.stream_turn(question))
    (tmp_path / 'ambiguous-order-source.json').write_text(json.dumps({'sdk': sdk, 'events': events}, ensure_ascii=False),
                                                        encoding='utf-8')
    assert any(e.get('issue', {}).get('code') == 'execution_not_authorized' for e in events)
    assert not any(r['tool_name'] in {'start_analysis', 'describe_dataset'}
                   for r in loop.context.analysis_state.tool_receipts)




@pytest.mark.parametrize('streaming', [False, True])
def test_sync_and_stream_use_same_main_plan_product_and_terminal_path(engine, streaming):
    import pandas as pd
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.m05_transport import M05Transport, _original_prompts
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    frame = pd.DataFrame({'date': pd.date_range('2026-09-01', periods=12), 'amount': [10] * 12})
    persist_original_data(loop,'orders', frame)
    loop.context.workspace.save_meta(loop.session_id)
    _record_trust_workflow(session_id=loop.session_id, state=loop.context.analysis_state, dataset='orders',
        df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    transport = M05Transport(original_calculation='明确计算订单记录数与amount总额')
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096, transport=transport, request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = loop.client.for_purpose()
    if streaming:
        declare_review_original(loop,original='明确计算订单记录数与amount总额')
        events = list(loop.stream_turn('明确计算订单记录数与amount总额'))
        assert not any(e['type'] == 'error' for e in events), events
        body = ''.join(e['text'] for e in events if e['type'] == 'text_delta')
    else:
        declare_review_original(loop,original='明确计算订单记录数与amount总额')
        body = loop.run_turn_structured('明确计算订单记录数与amount总额').content
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert answer['body'] == body
    assert all(r['status'] == 'answered' for r in answer['requirement_outcomes'])
    assert any(c['value'] == 12 and c['target'].get('statistic') == 'rows' for c in answer['source_snapshot']['claims'])
    assert any(c['value'] == 120 and c['target'].get('statistic') == 'sum' for c in answer['source_snapshot']['claims'])
    assert [t for c in transport.calls if c['role']=='main' for t in c['tools']] == ['start_analysis', 'describe_dataset', 'submit_answer']


def test_topn_parameter_is_not_a_measured_record_count(engine):
    import pandas as pd
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    persist_original_data(loop,'orders', pd.DataFrame({'amount': [1, None, 2]}))
    receipt, result = execute(loop, 'top_n', {'name': 'orders', 'sort_by': 'amount', 'n': 12})
    assert len(result['records']) == 3 and result['n'] == 3 and result['parameters']['n'] == 12
    claims = resolve_native_products(session_id=loop.session_id, receipt_id=receipt)[0]
    returned=[c for c in claims if c['basis_refs'][0]['result_path']==['n']]
    assert len(returned)==1 and returned[0]['value']==3 and returned[0]['unit']=='条'
    assert not any(c['value'] == 12 and c.get('target', {}).get('statistic') in {'rows', 'count'} for c in claims)
