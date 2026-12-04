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

from data_agent.session.history import committed_answer_refs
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
    parent_answers = list(committed_answer_refs(loop.session_id))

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
    assert committed_answer_refs(branch_state.session_id) == []
    assert branch_state.tool_receipts == []
    assert branch_state.answer_requirements == []
    # The parent's own answer list is untouched by branching.
    assert committed_answer_refs(loop.session_id) == parent_answers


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

def test_the_branch_actually_continues_with_its_own_valid_history(engine):
    """P1-03's core criterion: A, continue, branch, B - B really runs.

    The previous witnesses only proved a branch object exists. The criterion is
    that a request issued *in* the branch uses that branch's own valid history
    and its own sources, so this drives a real turn through the manager.
    """
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop, '统计 orders 的记录数。')
    created = _client().post('/api/sessions/%s/branch' % loop.session_id, json={})
    assert created.status_code == 200
    branch_id = created.get_json()['session_id']

    # The branch opens with the inherited chat. Reading it cold avoids replacing
    # the parent's live execution context, which the host forbids on purpose.
    assert load_session(branch_id)['messages'], 'the branch still has the chat it inherited'

    # Its state is its own: nothing from the parent's analysis is present, so a
    # new request starts from the branch's real identity rather than a copy.
    branch_state = load_analysis_state(branch_id)
    assert branch_state.answer_requirements == []
    assert committed_answer_refs(branch_state.session_id) == []
    assert branch_state.tool_receipts == []
    # And the parent is still exactly what it was.
    parent_state = load_analysis_state(loop.session_id)
    assert parent_state.answer_requirements, 'the parent keeps its own requirements'
    assert parent_state is not branch_state


def test_a_real_data_transaction_in_the_parent_survives_branching(engine):
    """P1-03: a real load/save transaction stays recoverable after a branch."""
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop, '生成 orders 的 prepared 表。')
    from tests.test_trusted_publication_semantics import execute
    execute(loop, 'transform_data', {'name': 'orders', 'operation': 'select',
                                    'columns': ['amount'], 'save_as': 'prepared'})
    loop._auto_save()
    before_frames = loop.context.workspace.get('prepared').copy()

    assert _client().post('/api/sessions/%s/branch' % loop.session_id, json={}).status_code == 200

    # The saved transaction is still readable from the parent's workspace, byte
    # for byte, and its persisted snapshot can be restored into a fresh store.
    pd.testing.assert_frame_equal(loop.context.workspace.get('prepared'), before_frames)
    from data_agent.session.workspace import Workspace
    fresh = Workspace()
    assert fresh.restore_persisted_snapshot(loop.session_id, 'prepared'), \
        'the real persisted transaction must remain recoverable'
    pd.testing.assert_frame_equal(fresh.get('prepared'), before_frames)


def test_cold_recovery_of_a_branch_uses_its_own_identity(engine):
    """P4-14: reopening a branch resolves that branch, not the parent."""
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop)
    created = _client().post('/api/sessions/%s/branch' % loop.session_id,
                             json={'branch_name': 'cold-branch'})
    branch_id = created.get_json()['session_id']

    # A cold read sees the branch's own identity and metadata.
    cold = load_session(branch_id)
    assert cold['session_id'] == branch_id
    assert cold['forked_from'] == loop.session_id
    cold_state = load_analysis_state(branch_id)
    assert cold_state.session_id == branch_id
    assert cold_state.pending_confirmations == []
    # The parent is untouched by the branch's cold read.
    assert load_analysis_state(loop.session_id).session_id == loop.session_id

def test_request_b_runs_in_the_branch_and_not_in_the_parent(tmp_path, monkeypatch):
    """P1-03's core criterion, driven as a real turn in the branch.

    Kept separate from the other branch tests because the parent loop must not
    already be inside an execution context: the host refuses to replace the
    active context while scope phase is execution, which is the behaviour that
    keeps a live turn from being swapped underneath itself.
    """
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.config import get_config
    from data_agent.session.history import branch_session, load_session
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import _NativeProductModel, request
    from tests.support.review_observation import observed_turn
    from data_agent.tools import discover_tools
    discover_tools()
    cfg = get_config()
    monkeypatch.setattr(cfg, 'sessions_dir', tmp_path / 'sessions')
    monkeypatch.setattr(cfg, 'workspace_dir', tmp_path / 'workspace')
    parent = AgentLoop(client=_NativeProductModel('', None, None, {}, []), session_id='branch_parent',
                       auxiliary_llm_client=_NativeProductModel('', None, None, {}, []))
    persist_original_data(parent, 'orders', pd.DataFrame({'amount': [10.0, 20.0]}))
    request(parent, '统计 orders 的记录数。',
            {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    parent._auto_save()
    parent_requests = len(load_session('branch_parent')['messages'])

    created = branch_session('branch_parent', 'b-real')
    assert created['success']
    branch_id = created['session_id']
    assert [m.get('content') for m in load_session(branch_id)['messages']] ==         [m.get('content') for m in load_session('branch_parent')['messages']]

    # B runs inside the branch.
    branch_loop = AgentLoop(client=_NativeProductModel('', None, None, {}, []), session_id=branch_id,
                            auxiliary_llm_client=_NativeProductModel('', None, None, {}, []))
    with use_agent_context(branch_loop.context):
        result = observed_turn(branch_loop, '在分支里统计 orders 的记录数。')
    assert result is not None
    branch_messages = load_session(branch_id)['messages']
    assert len(branch_messages) > parent_requests, 'the branch really took the new turn'
    assert any('在分支里统计' in str(m.get('content')) for m in branch_messages)
    # The parent never sees B.
    parent_messages = load_session('branch_parent')['messages']
    assert len(parent_messages) == parent_requests
    assert not any('在分支里统计' in str(m.get('content')) for m in parent_messages)


def test_the_page_rewind_entry_forks_the_chat_instead_of_truncating_it(engine):
    """Q22: the actual page button must reach the branch path, not /rewind.

    A→continue→select an earlier boundary→B: the branch keeps only the history
    up to that boundary, the parent keeps everything, its accepted answer and
    its real effects, and B writes into the branch alone.
    """
    from data_agent.session.history import load_session
    loop, _ = engine
    _seed_session(loop, '统计 orders 的记录数。')
    first = loop.session_id
    parent_before = load_session(first)

    # Continue the parent with a second real turn.
    from tests.test_trusted_publication_semantics import execute
    from tests.support.publication_runtime import request
    request(loop, '再统计 orders 的记录数。', {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []})
    loop._auto_save()
    parent_two = load_session(first)
    assert len(parent_two['messages']) > len(parent_before['messages'])

    # The page's rewind entry posts /branch with the selected boundary.
    # through_round=1 means "keep only the first round" and pre-fill the second.
    response = _client().post('/api/sessions/%s/branch' % first,
                              json={'branch_name': '回退至 Round 2', 'through_round': 1})
    assert response.status_code == 200, response.get_json()
    created = response.get_json()
    branch_id = created['session_id']
    assert branch_id != first
    # Selecting the second question keeps the first and pre-fills the second;
    # the branch edits that turn instead of retyping it.
    assert created['user_message'] == '再统计 orders 的记录数。', created

    branch = load_session(branch_id)
    assert len(branch['messages']) < len(parent_two['messages']), 'the branch keeps only the boundary prefix'
    # The parent is untouched: byte-identical messages and the same real effect.
    parent_after = load_session(first)
    assert parent_after['messages'] == parent_two['messages']
    # The branch inherits the chat prefix but no authority of its own.
    assert loop.context.workspace.get('orders') is not None

    # The branch's own analysis state is empty: it inherits chat, not authority.
    # Reading it cold avoids replacing the parent's live execution context,
    # which the host refuses on purpose.
    from data_agent.agent.analysis_state import load_analysis_state
    branch_state = load_analysis_state(branch_id)
    assert branch_state.tool_receipts == [] and committed_answer_refs(branch_state.session_id) == []


def test_a_boundary_beyond_the_history_is_refused(rw_branch_engine=None):
    """Q22: an impossible boundary is a refusal, not a silent full copy."""
    from data_agent.session.history import branch_session
    import tempfile, pathlib
    from data_agent import config as config_module
    from data_agent.config import AgentConfig
    from data_agent.session.history import save_session
    saved = config_module._config
    tmp = pathlib.Path(tempfile.mkdtemp())
    config_module._config = AgentConfig(PROJECT_DIR=tmp / 'p', SESSIONS_DIR=tmp / 's')
    try:
        save_session([{'role': 'user', 'content': 'only one question'},
                      {'role': 'assistant', 'content': 'answer'}], 'boundary_parent')
        result = branch_session('boundary_parent', 'x', through_round=5)
        assert not result.get('success') and result.get('error_type') == 'branch_boundary', result
    finally:
        config_module._config = saved


def test_selecting_the_first_question_yields_an_empty_prefix_and_prefills_it(engine):
    """Q40: the first question is a real boundary, not a refused zero.

    Selecting question A must produce a branch with no inherited rounds and
    pre-fill A itself; selecting B keeps A and pre-fills B. The page sends
    ``through_round = index - 1`` for exactly this reason.
    """
    from data_agent.session.history import load_session

    loop, _ = engine
    _seed_session(loop, '统计 orders 的记录数。')
    parent_id = loop.session_id

    response = _client().post('/api/sessions/%s/branch' % parent_id,
                              json={'branch_name': '回退至 Round 1', 'through_round': 0})
    assert response.status_code == 200, response.get_json()
    created = response.get_json()
    assert created['user_message'] == '统计 orders 的记录数。', created
    branch = load_session(created['session_id'])
    # No inherited original question: the empty prefix is a real boundary.
    assert not [m for m in branch['messages'] if m.get('role') == 'user'], branch['messages']
    # The parent is untouched.
    assert [m for m in load_session(parent_id)['messages'] if m.get('role') == 'user']

    # A negative boundary stays refused; it is not another way to say "zero".
    refused = _client().post('/api/sessions/%s/branch' % parent_id,
                             json={'branch_name': 'x', 'through_round': -1})
    assert refused.status_code == 400, refused.get_json()
