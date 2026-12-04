"""M06 source, formula selection, actual computation, and recovery through HTTP."""

from data_agent.session.history import committed_answer_refs
import hashlib
import io
import json

import pytest

from tests.test_shared_contract_normal_chains import engine as http_engine


@pytest.mark.parametrize('choice,net', [('both', 86), ('coupon', 96), ('skipped', None),
                                        ('wrong_card', 86), ('wrong_session', 86),
                                        ('missing', None), ('wrong_version', None), ('changed_source', None)])
def test_original_m06_raw_proposal_and_real_formula_have_separate_dependencies(http_engine, tmp_path, choice, net):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from tests.support.n2_browser_author import M06MatrixAuthor
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_shared_contract_normal_chains import _events, _cold_refresh_answer
    from tests.support.publication_inputs import read_original_frame
    from tests.support.source_units import external_source_write

    _, cfg = http_engine
    author, dispatches = M06MatrixAuthor(), []
    sdk = fixed_client(author, dispatches)
    manager = AgentManager(client_factory=lambda **_: sdk, auxiliary_client_factory=sdk.for_purpose)
    app = create_app()
    app.config['agent_manager'] = manager
    source = tmp_path / 'original-inputs'
    source.mkdir()
    _write_fixtures(source)
    sid = 'm06_dependency_' + choice
    original = author.spec['prompts'][2]
    raw = (source / 'M06-promo.csv').read_bytes()
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'M06-promo.csv')}).get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        first = _events(http.post('/api/chat', json={'session_id': sid, 'message': original, 'uploads': [ticket]}))
        card, = [value for kind, value in first if kind == 'suspended']
        loop = manager.get(sid)
        before = tuple(loop.context.analysis_state.tool_receipts)
        assert not any(row['tool_name'] == 'transform_data' for row in before)
        assert not committed_answer_refs(loop.session_id)
        first_load, = [row['arguments'] for row in loop.context.analysis_state.tool_receipts
                       if row['tool_name']=='load_data']
        assert first_load=={'source':'upload:'+ticket['upload_id'],'name':'m06_promo'}
        expected_aggregation={'name':'m06_promo','operation':'group_aggregate','group_by':['channel'],
            'aggregations':[{'column':name,'functions':['sum']} for name in
                            ['incremental_revenue','coupon_cost','channel_cost']]}
        # The fixed author has queued aggregation for after the card.
        assert author.turns[2].actions==[('transform_data',expected_aggregation)]
        options = [option for option in card['options'] if option['value'] != 'unconfirmed']
        assert [json.loads(option['value'])['cost_columns'] for option in options] == [
            ['coupon_cost'], ['coupon_cost', 'channel_cost']]
        (tmp_path / 'precard.json').write_text(json.dumps({'choice':choice, 'source_sha256':ticket['sha256'],
            'queued_author_input':expected_aggregation, 'card':card, 'sdk':dispatches}, ensure_ascii=False), encoding='utf-8')
        if choice == 'missing':
            assert http.get('/api/sessions/' + sid).get_json()['active_confirmation']['confirmation_id'] == card['confirmation_id']
            assert tuple(loop.context.analysis_state.tool_receipts) == before
            return
        selected = 'skipped' if choice == 'skipped' else options[0 if choice == 'coupon' else 1]['value']
        if choice=='both':
            # Resume the durable card and budget on a new runtime.
            manager=AgentManager(client_factory=lambda **_:sdk,auxiliary_client_factory=sdk.for_purpose)
            app.config['agent_manager']=manager
            from contextvars import Context
            loop=Context().run(manager.get_or_create,session_id=sid)
            assert tuple(loop.context.analysis_state.tool_receipts)==before
        # The independent verdict author follows the actual chosen formula;
        # all value, source and receipt assertions remain outside that author.
        model = author.turns[2]
        model.net = net
        author.reviewers[2].net = net  # Independent chosen-card oracle, fixed before resumed execution.
        model.costs = ['coupon_cost'] if choice == 'coupon' else ['coupon_cost', 'channel_cost']
        if choice == 'changed_source':
            identity=loop.context.workspace._publication_data_identity('m06_promo')
            changed=read_original_frame(loop,'m06_promo')
            changed.loc[0, 'incremental_revenue'] += 100
            external_source_write(loop,'m06_promo',changed)
            assert read_original_frame(loop,'m06_promo').equals(changed)
            assert not loop.context.workspace._receipt_identity_matches('m06_promo',identity)
        resume = {'session_id': sid,
            'confirmation_id': card['confirmation_id'], 'expected_version': card['version'] + (choice == 'wrong_version'),
            'user_response': selected, 'idempotency_key': 'actual_' + choice}
        if choice in {'wrong_card', 'wrong_session'}:
            changed = {'confirmation_id': 'different_card'} if choice == 'wrong_card' else {'session_id': sid + '_other'}
            if choice == 'wrong_session':
                from contextvars import Context
                other = Context().run(manager.get_or_create, session_id=changed['session_id'])
                assert other.session_id != loop.session_id
            calls_before = len(dispatches)
            refused = http.post('/api/chat/resume', json={**resume, **changed})
            assert refused.status_code == 404
            rejected = refused.get_json()
            attempted_id = changed.get('confirmation_id', card['confirmation_id'])
            assert rejected == {'error': f'runtime confirmation {attempted_id} not found'}
            assert len(dispatches) == calls_before
            assert tuple(loop.context.analysis_state.tool_receipts) == before
            assert not committed_answer_refs(loop.session_id)
            active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
            assert (active['confirmation_id'], active['version']) == (card['confirmation_id'], card['version'])
            (tmp_path / 'rejected-resume.json').write_text(json.dumps(rejected, ensure_ascii=False), encoding='utf-8')
        resumed = http.post('/api/chat/resume', json=resume)
        if choice in {'wrong_version', 'changed_source'}:
            rejected = _events(resumed)
            assert [value for kind, value in rejected if kind == 'error']
            assert not [value for kind, value in rejected if kind == 'turn_end'
                        and value['status'] == 'completed']
            assert tuple(loop.context.analysis_state.tool_receipts) == before
            assert not committed_answer_refs(loop.session_id)
            return
        events = _events(resumed)
        end, = [value for kind, value in events if kind == 'turn_end']
        assert end['status'] == 'completed', events
        aggregate, = [row['arguments'] for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='transform_data']
        assert aggregate==expected_aggregation
        saved, = [row for row in load_session(sid)['messages'] if row.get('answer_ref')]
        answer = read_answer(sid, saved['answer_ref'])
        assert answer['body'] == end['reply_content']
        values = [row for row in answer['source_snapshot']['claims']
                  if row['target'].get('statistic') == 'accounting_net']
        if net is None:
            assert not values
            assert all(row['status'] != 'answered' for row in answer['requirement_outcomes'])
        else:
            assert {float(row['value']) for row in values} == {net}
            assert all(row['derivation']['confirmation_id'] == card['confirmation_id']
                       and row['derivation']['response_id'] == 'actual_' + choice
                       and row['derivation']['formula'] == json.loads(selected) for row in values)
        if net is not None:
            receipt_count=len(loop.context.analysis_state.tool_receipts)
            call_count=len(dispatches)
            answer_path=cfg.sessions_resolved/sid/saved['answer_ref']['path']
            answer_bytes=answer_path.read_bytes()
            replay=_events(http.post('/api/chat/resume',json={'session_id':sid,
                'confirmation_id':card['confirmation_id'],'expected_version':card['version'],
                'user_response':selected,'idempotency_key':'actual_'+choice}))
            repeated,=[value for kind,value in replay if kind=='turn_end']
            assert repeated['status']=='completed' and repeated['reply_content']==answer['body']
            assert len(loop.context.analysis_state.tool_receipts)==receipt_count and len(dispatches)==call_count
            assert answer_path.read_bytes()==answer_bytes
        _cold_refresh_answer(cfg, sid, saved, answer)
        (tmp_path / 'dependency-evidence.json').write_text(json.dumps({
            'choice': choice, 'expected_net': net, 'independent_sum_action': aggregate,
            'confirmation_id': card['confirmation_id'], 'accepted_answer': answer,
            'sdk': dispatches}, ensure_ascii=False), encoding='utf-8')


def test_original_m06_five_questions_keep_three_real_confirmations_and_versioned_formula(http_engine,tmp_path):
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from scripts.testing.run_p08_http_matrix import _choice
    from tests.support.n2_browser_author import M06MatrixAuthor
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_shared_contract_normal_chains import _events,_cold_refresh_answer
    _,cfg=http_engine
    author=M06MatrixAuthor();dispatches=[];sdk=fixed_client(author,dispatches)
    manager=AgentManager(client_factory=lambda **_:sdk,auxiliary_client_factory=sdk.for_purpose)
    app=create_app();app.config['agent_manager']=manager
    originals=tmp_path/'original-full-inputs';originals.mkdir();_write_fixtures(originals)
    spec=author.spec;sid='m06_original_five';cards=[];answers=[];saved_originals={};runs=[]
    assert len(spec['prompts'])==5 and set(spec['confirmations'])=={'2','3','5'}
    with app.test_client() as http:
        for turn,original in enumerate(spec['prompts'],1):
            uploads=[]
            for stage in spec['upload_stages']:
                if stage['before_prompt']!=turn:continue
                for filename in stage['fixtures']:
                    raw=(originals/filename).read_bytes()
                    uploaded=http.post('/api/upload',data={'file':(io.BytesIO(raw),filename)},
                        content_type='multipart/form-data')
                    assert uploaded.status_code==200
                    ticket=uploaded.get_json()
                    assert ticket['sha256'].removeprefix('sha256:')==hashlib.sha256(raw).hexdigest()
                    uploads.append(ticket)
            first_call=len(dispatches)
            events=_events(http.post('/api/chat',json={'session_id':sid,'message':original,'uploads':uploads}))
            suspended=[row for kind,row in events if kind=='suspended']
            assert len(suspended)==int(str(turn) in spec['confirmations']),events
            if suspended:
                card,=suspended;selected=_choice(card,spec['confirmations'][str(turn)])
                assert selected is not None
                cards.append((turn,card['confirmation_id']))
                events.extend(_events(http.post('/api/chat/resume',json={'session_id':sid,
                    'confirmation_id':card['confirmation_id'],'expected_version':card['version'],
                    'idempotency_key':'m06_original_'+str(turn),'user_response':selected})))
            end=[row for kind,row in events if kind=='turn_end'][-1]
            assert end['status']=='completed' and not any(kind=='error' for kind,_ in events),events
            saved,=[row for row in load_session(sid)['messages'] if row.get('reply_id')==end['reply_id'] and row.get('answer_ref')]
            answer=read_answer(sid,saved['answer_ref'])
            assert answer['body']==end['reply_content']
            nets=[float(row['value']) for row in answer['source_snapshot']['claims']
                  if row['target'].get('statistic')=='accounting_net']
            if turn in (1,2):
                assert not nets and all(row['status']!='answered' for row in answer['requirement_outcomes'])
            else:
                assert set(nets)=={96 if turn==5 else 86}
                assert all(row['status']=='answered' for row in answer['requirement_outcomes'])
            if turn==1:
                assert 'missing_orders' in answer['body'] and '上传' in answer['body']
                assert not answer['source_snapshot']['claims']
            if turn in (3,5):
                net_claims=[row for row in answer['source_snapshot']['claims'] if row['target'].get('statistic')=='accounting_net']
                assert all(row['derivation']['confirmation_id']==cards[-1][1] for row in net_claims)
            if turn==4:
                assert all(row['derivation']['confirmation_id']==cards[-1][1]
                    for row in answer['source_snapshot']['claims'] if row['target'].get('statistic')=='accounting_net')
            answer_path=cfg.sessions_resolved/sid/saved['answer_ref']['path']
            saved_originals[answer_path]=answer_path.read_bytes()
            answers.append((saved,answer));runs.append({'turn':turn,'original':original,'events':events})
    assert [turn for turn,_ in cards]==[2,3,5] and len({cid for _,cid in cards})==3
    old=answers[2][1]['source_snapshot']['data_identities']['m06_promo']
    new=answers[4][1]['source_snapshot']['data_identities']['m06_promo']
    assert old!=new and old['version_id']!=new['version_id']
    assert all(path.read_bytes()==raw for path,raw in saved_originals.items())
    last_saved,last_answer=answers[-1]
    _cold_refresh_answer(cfg,sid,last_saved,last_answer)
    assert all(path.read_bytes()==raw for path,raw in saved_originals.items())
    (tmp_path/'full-original-chain.json').write_text(json.dumps({'original_questions':spec['prompts'],
        'cards':cards,'runs':runs,'answers':[answer for _,answer in answers],'sdk':dispatches,'Provider':0},
        ensure_ascii=False,indent=2),encoding='utf-8')
