"""P1-03 / P4-14: going back is a session branch, not a business rollback.

Plan P1-03: change rewind into a session branch and exit the historical
transaction rollback of business goals and obligations. P4-14 adds the cold
side: after a branch, recovery follows the branch's own real identity, and no
old confirmation card comes back to life.

The four criteria are witnessed here against the real endpoints and the real
session store, not against a fixture's model of them:

1. A → continue → branch → B uses only the valid history;
2. the old answer is unchanged by branching;
3. an external effect is never claimed to have been rolled back;
4. a real load/save transaction stays recoverable.

`branch_session` already documented "inherit chat only; analysis authority
belongs to the new session"; these tests check that the Web entry actually
behaves that way.
"""
import json
import pathlib

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: F401


def _client():
    from data_agent.web.app import create_app
    app = create_app()
    return app.test_client()


def _seed_session(loop, question='统计 orders 的记录数。'):
    """One real turn: a canonical request plus the message history it produced."""
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    persist_original_data(loop, 'orders', pd.DataFrame({'amount': [10.0, 20.0]}))
    request(loop, question, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []})
    loop._auto_save()
    return loop


def test_branch_inherits_chat_and_no_analysis_authority(engine):
    """1 + 2: the branch keeps the conversation, not the parent's authority."""
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop)
    parent = load_session(loop.session_id)
    parent_messages = list(parent['messages'])
    parent_answers = list(loop.context.analysis_state.accepted_answers)

    response = _client().post('/api/sessions/%s/branch' % loop.session_id,
                              json={'branch_name': 'try-another-window'})
    assert response.status_code == 200, response.get_json()
    branch_id = response.get_json()['session_id']
    assert branch_id != loop.session_id

    branch = load_session(branch_id)
    assert [m.get('content') for m in branch['messages']] == [m.get('content') for m in parent_messages], \
        'the branch keeps the exact chat it inherited'
    assert branch.get('forked_from') == loop.session_id
    assert branch.get('branch_name') == 'try-another-window'

    # Analysis authority is the new session's own: no accepted answer, no
    # receipts and no requirements are copied across.
    from data_agent.agent.analysis_state import load_analysis_state
    branch_state = load_analysis_state(branch_id)
    assert branch_state.accepted_answers == []
    assert branch_state.tool_receipts == []
    assert branch_state.answer_requirements == []
    # The parent's own answer list is untouched by branching.
    assert loop.context.analysis_state.accepted_answers == parent_answers


def test_branching_does_not_rewrite_the_parent_or_claim_a_rollback(engine):
    """2 + 3: an external effect stays as it was; nothing says it was undone."""
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop, '生成 orders 的 prepared 表。')
    from tests.test_trusted_publication_semantics import execute
    execute(loop, 'transform_data', {'name': 'orders', 'operation': 'select',
                                    'columns': ['amount'], 'save_as': 'prepared'})
    loop._auto_save()
    parent_before = load_session(loop.session_id)
    prepared_before = loop.context.workspace.get('prepared')
    receipts_before = list(loop.context.analysis_state.tool_receipts)

    response = _client().post('/api/sessions/%s/branch' % loop.session_id, json={})
    assert response.status_code == 200, response.get_json()

    # The parent's history and its real effect are exactly as they were.
    parent_after = load_session(loop.session_id)
    assert parent_after['messages'] == parent_before['messages']
    pd.testing.assert_frame_equal(loop.context.workspace.get('prepared'), prepared_before)
    assert loop.context.analysis_state.tool_receipts == receipts_before
    # And no field anywhere claims the transform was rolled back.
    body = json.dumps(response.get_json(), ensure_ascii=False)
    assert 'rollback' not in body and '回滚' not in body


def test_a_branch_is_discoverable_and_a_missing_parent_is_refused(engine):
    """4: the branch is a real session that can be listed and opened."""
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop)
    client = _client()
    created = client.post('/api/sessions/%s/branch' % loop.session_id, json={'branch_name': 'b1'})
    assert created.status_code == 200
    branch_id = created.get_json()['session_id']
    listed = client.get('/api/sessions/%s/branches' % loop.session_id).get_json()['branches']
    assert [row['session_id'] for row in listed] == [branch_id]
    assert load_session(branch_id) is not None
    # A parent that does not exist is refused rather than silently created.
    assert client.post('/api/sessions/does_not_exist/branch', json={}).status_code == 400


def test_an_old_confirmation_does_not_come_back_in_the_branch(engine):
    """P4-14: the new session has no pending card from the parent."""
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop)
    # A pending card exists in the parent state at branch time.
    loop.context.analysis_state.pending_confirmations = [
        {'confirmation_id': 'cf_parent_card', 'question': '父会话的待确认', 'options': []}]
    loop.context.analysis_state.save()
    created = _client().post('/api/sessions/%s/branch' % loop.session_id, json={})
    assert created.status_code == 200
    branch_state = load_analysis_state(created.get_json()['session_id'])
    assert branch_state.pending_confirmations == [], 'an old card must not revive in the branch'
    assert branch_state.active_business_requirement_id == ''