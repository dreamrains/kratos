"""Current request projection can expose evidence without inventing work."""
from copy import deepcopy
import json
from tests.test_trusted_publication_semantics import engine


def test_projection_preserves_original_obligations_and_does_not_register_a_plan(engine):
    from data_agent.agent.publication.runtime import publication_prompt
    loop,_=engine
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','content':'说明两种竞争解释及区分它们所需的证据。','request_id':'original-explanations'})
    loop._prepare_analysis_turn(loop.messages[-1]['content'])
    state=loop.context.analysis_state
    before=deepcopy(state.__dict__)
    prompt=publication_prompt(loop)
    assert publication_prompt(loop)==prompt and state.__dict__==before
    assert not state.analysis_plan and state.hypothesis_sets==[] and state.evidence_records==[]
    assert len(state.answer_requirements)==1
    assert state.answer_requirements[0]['original_text']==loop.messages[-1]['content']
    tools={t['name'] for t in loop._tools_for_current_round()}
    assert 'submit_answer' in tools and 'record_analysis_plan' not in tools
