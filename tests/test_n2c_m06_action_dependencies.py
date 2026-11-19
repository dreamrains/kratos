"""C14 binds independent raw sums; only a real exact card binds the net formula."""
import hashlib
import io
import json

import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: F401


@pytest.mark.parametrize('choice,net', [('both', 86), ('coupon', 96), ('skipped', None),
                                        ('missing', None), ('wrong_version', None), ('changed_source', None)])
def test_original_m06_raw_proposal_and_real_formula_have_separate_dependencies(engine, tmp_path, choice, net):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    from tests.support.n2_browser_author import M06MatrixAuthor
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_shared_contract_normal_chains import _events, _cold_refresh_export

    _, cfg = engine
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
        assert not loop.context.analysis_state.accepted_answers
        permissions = [json.loads(row['messages'][-1]['content']) for row in dispatches
                       if row['purpose'] == 'execution_authorization']
        permission, = permissions
        aggregate, = [row['action']['arguments'] for row in permission['proposed_actions'].values()
                      if row['name'] == 'transform_data']
        parameters = json.loads(aggregate['params'])
        assert aggregate['operation'] == 'group_aggregate' and parameters['group_by'] == ['channel']
        assert parameters['agg'] == {name: ['sum'] for name in
                                                ['incremental_revenue', 'coupon_cost', 'channel_cost']}
        options = [option for option in card['options'] if option['value'] != 'unconfirmed']
        assert [json.loads(option['value'])['cost_columns'] for option in options] == [
            ['coupon_cost'], ['coupon_cost', 'channel_cost']]
        (tmp_path / 'precard.json').write_text(json.dumps({'choice':choice, 'source_sha256':ticket['sha256'],
            'independent_sum_action':aggregate, 'card':card, 'sdk':dispatches}, ensure_ascii=False), encoding='utf-8')
        if choice == 'missing':
            assert http.get('/api/sessions/' + sid).get_json()['active_confirmation']['confirmation_id'] == card['confirmation_id']
            assert tuple(loop.context.analysis_state.tool_receipts) == before
            return
        selected = 'skipped' if choice == 'skipped' else options[0 if choice == 'coupon' else 1]['value']
        # The independent verdict author follows the actual chosen formula;
        # all value, source and receipt assertions remain outside that author.
        model = author.turns[2]
        model.net = net
        model.costs = ['coupon_cost'] if choice == 'coupon' else ['coupon_cost', 'channel_cost']
        if choice == 'changed_source':
            from data_agent.agent.context import use_agent_context
            with use_agent_context(loop.context):
                changed = loop.context.workspace.get('m06_promo').copy()
                changed.loc[0, 'incremental_revenue'] += 100
                loop.context.workspace.add('m06_promo', changed)
        resumed = http.post('/api/chat/resume', json={'session_id': sid,
            'confirmation_id': card['confirmation_id'], 'expected_version': card['version'] + (choice == 'wrong_version'),
            'user_response': selected, 'idempotency_key': 'actual_' + choice})
        if choice in {'wrong_version', 'changed_source'}:
            rejected = _events(resumed)
            assert [value for kind, value in rejected if kind == 'error']
            assert not [value for kind, value in rejected if kind == 'turn_end'
                        and value['status'] == 'completed']
            assert tuple(loop.context.analysis_state.tool_receipts) == before
            assert not loop.context.analysis_state.accepted_answers
            return
        events = _events(resumed)
        end, = [value for kind, value in events if kind == 'turn_end']
        assert end['status'] == 'completed', events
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
        assert len([row for row in dispatches if row['purpose'] == 'execution_authorization']) == 1
        assert _cold_refresh_export(cfg, sid, saved, answer)['export_sha256']
        (tmp_path / 'dependency-evidence.json').write_text(json.dumps({
            'choice': choice, 'expected_net': net, 'independent_sum_action': aggregate,
            'confirmation_id': card['confirmation_id'], 'accepted_answer': answer,
            'sdk': dispatches}, ensure_ascii=False), encoding='utf-8')
