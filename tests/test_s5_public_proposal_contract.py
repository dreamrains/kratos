"""Replay unedited natural proposals at the actual public registry boundary."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('proposal_index', range(5))
def test_original_natural_proposals_cannot_reenter_retired_public_registration(engine, proposal_index):
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.tool_execution import bind_turn_owner
    from data_agent.tools.registry import registry
    loop, _ = engine
    loop._reset_turn_tracking()
    contract = json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text(encoding='utf-8'))
    original = contract['scenario_inputs']['M05']['prompts'][0]
    proposals = json.loads(Path('tests/fixtures/s5-refactor-diag01/original-plan-proposals.json').read_text(encoding='utf-8'))
    loop.messages.append({'role': 'user', 'content': original, 'request_id': 'unaltered_natural_proposal'})
    loop._auto_save()
    frame = RequestFrame.capture(loop)
    loop._active_request_frame = frame
    before = deepcopy(loop.context.analysis_state.__dict__)
    with bind_turn_owner(loop, frame):
        result = registry.execute('record_analysis_plan', proposals[proposal_index])
    assert result.data['code'] == 'unknown_tool', result.data
    assert loop.context.analysis_state.__dict__ == before
