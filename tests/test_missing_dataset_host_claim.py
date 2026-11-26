"""Inventory is host-owned; the public terminal cannot replace it."""
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine


def test_missing_dataset_claim_rejects_existing_target_and_tampered_inventory(engine):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.turns import prepare_terminal_draft,terminal_tool_definition
    from data_agent.agent.publication import runtime
    from data_agent.tools.registry import ToolDefinition
    from tests.test_s5_typed_terminal import _computed,_submission
    loop,_=engine
    frame=_computed(loop)
    attack={'content':[],'available_datasets':['zeta']}
    errors=ToolDefinition(**terminal_tool_definition(),func=lambda **kwargs:None).argument_errors(attack)
    assert errors and any(error.get('path')==['available_datasets'] for error in errors)
    with pytest.raises(ContractError):
        prepare_terminal_draft(loop,_submission(frame,attack))
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],
        review_original=json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']['prompts'][0], authorization_permissions='all')
    candidate=prepare_terminal_draft(loop,_submission(frame,{'content':[]}))
    body,error=runtime.publish(loop,candidate)
    assert error is None and '12' in body
    answer=loop._accepted_answer
    assert any(c['target'].get('statistic')=='rows' and c['value']==12 for c in answer['source_snapshot']['claims'])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
